(function (global) {
  "use strict";

  const SpeechRecognitionCtor =
    global.SpeechRecognition || global.webkitSpeechRecognition || null;

  function isSynthesisSupported() {
    return (
      "speechSynthesis" in global &&
      typeof global.SpeechSynthesisUtterance !== "undefined"
    );
  }

  function isRecognitionSupported() {
    return Boolean(SpeechRecognitionCtor);
  }

  function isSecureContextForMic() {
    if (global.isSecureContext) return true;
    const host = (global.location && global.location.hostname) || "";
    return host === "localhost" || host === "127.0.0.1";
  }

  async function requestMicrophonePermission() {
    if (
      !global.navigator ||
      !global.navigator.mediaDevices ||
      typeof global.navigator.mediaDevices.getUserMedia !== "function"
    ) {
      return { granted: true, reason: null };
    }
    try {
      const stream = await global.navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((track) => track.stop());
      return { granted: true, reason: null };
    } catch (err) {
      const name = (err && err.name) || "NotAllowedError";
      if (name === "NotFoundError" || name === "DevicesNotFoundError") {
        return {
          granted: false,
          code: "audio-capture",
          message:
            "No microphone was detected. Connect a microphone and check your system audio input settings, or type your answer manually.",
        };
      }
      return {
        granted: false,
        code: "not-allowed",
        message:
          "Microphone permission is blocked. Click the site settings icon in Chrome's address bar (or open Chrome Settings -> Privacy and security -> Site settings -> Microphone) to allow microphone access, then retry.",
      };
    }
  }

  function getVoices() {
    if (!isSynthesisSupported()) return [];
    try {
      return global.speechSynthesis.getVoices() || [];
    } catch (err) {
      return [];
    }
  }

  function onVoicesChanged(callback) {
    if (!isSynthesisSupported() || typeof callback !== "function") return;
    if ("onvoiceschanged" in global.speechSynthesis) {
      global.speechSynthesis.addEventListener("voiceschanged", callback);
    }
  }

  function stopSpeaking() {
    if (!isSynthesisSupported()) return;
    try {
      global.speechSynthesis.cancel();
    } catch (err) {
    }
  }

  function pauseSpeaking() {
    if (!isSynthesisSupported()) return false;
    try {
      if (global.speechSynthesis.speaking && !global.speechSynthesis.paused) {
        global.speechSynthesis.pause();
        return true;
      }
    } catch (err) {
    }
    return false;
  }

  function resumeSpeaking() {
    if (!isSynthesisSupported()) return false;
    try {
      if (global.speechSynthesis.paused) {
        global.speechSynthesis.resume();
        return true;
      }
    } catch (err) {
    }
    return false;
  }

  function isSpeaking() {
    if (!isSynthesisSupported()) return false;
    return Boolean(global.speechSynthesis.speaking);
  }

  function isSpeechPaused() {
    if (!isSynthesisSupported()) return false;
    return Boolean(global.speechSynthesis.paused);
  }

  function speak(text, options) {
    const opts = options || {};
    if (!isSynthesisSupported()) {
      if (typeof opts.onError === "function") {
        opts.onError("SpeechSynthesis is not supported in this browser.");
      }
      return false;
    }

    const cleaned = (text || "").trim();
    if (!cleaned) return false;

    stopSpeaking();

    try {
      const utterance = new global.SpeechSynthesisUtterance(cleaned);
      utterance.lang = opts.lang || "en-US";
      utterance.rate = typeof opts.rate === "number" ? opts.rate : 1.0;
      utterance.pitch = typeof opts.pitch === "number" ? opts.pitch : 1.0;

      if (opts.voiceURI) {
        const matched = getVoices().find((v) => v.voiceURI === opts.voiceURI);
        if (matched) utterance.voice = matched;
      }

      utterance.onstart = () => {
        if (typeof opts.onStart === "function") opts.onStart();
      };
      utterance.onpause = () => {
        if (typeof opts.onPause === "function") opts.onPause();
      };
      utterance.onresume = () => {
        if (typeof opts.onResume === "function") opts.onResume();
      };
      utterance.onend = () => {
        if (typeof opts.onEnd === "function") opts.onEnd();
      };
      utterance.onerror = (event) => {
        const reason = (event && event.error) || "speech-error";
        if (reason === "interrupted" || reason === "canceled") {
          return;
        }
        if (typeof opts.onError === "function") {
          opts.onError(`Unable to play AI voice (${reason}). You can still read the question on screen.`);
        }
      };

      global.speechSynthesis.speak(utterance);
      return true;
    } catch (err) {
      if (typeof opts.onError === "function") {
        opts.onError("SpeechSynthesis failed to start in this browser.");
      }
      return false;
    }
  }

  function mapRecognitionError(code) {
    switch (code) {
      case "not-allowed":
      case "service-not-allowed":
        return "Microphone permission was denied. Click the site settings icon in Chrome's address bar (or Chrome Settings -> Privacy and security -> Site settings -> Microphone) to allow access, then retry.";
      case "audio-capture":
        return "No microphone was detected. Connect a microphone or type your answer manually.";
      case "no-speech":
        return "We didn't catch any speech yet. Take your time, speak clearly into your microphone, and try again.";
      case "network":
        return "Speech recognition network error occurred. Check your internet connection or type your response manually.";
      case "aborted":
        return "Speech recognition was interrupted. Click Start Mic to continue.";
      default:
        return `Speech recognition error (${code || "unknown"}). Please retry or type your answer manually.`;
    }
  }

  function createRecognizer(callbacks) {
    const cb = callbacks || {};
    if (!isRecognitionSupported()) {
      return null;
    }

    const silenceTimeoutMs =
      typeof cb.silenceTimeoutMs === "number" ? cb.silenceTimeoutMs : 45000;

    let recognition = null;
    let active = false;
    let starting = false;
    let manualStop = false;
    let finalTranscript = "";
    let interimTranscript = "";
    let processedFinalCount = 0;
    let lastSpeechTimestamp = 0;
    let lastErrorCode = null;
    let restartTimer = null;

    function appendTranscriptSegment(base, addition) {
      const cleanBase = (base || "").trim();
      const cleanAdd = (addition || "").trim();
      if (!cleanAdd) return cleanBase;
      if (!cleanBase) return cleanAdd;
      if (cleanBase === cleanAdd || cleanBase.endsWith(" " + cleanAdd)) {
        return cleanBase;
      }
      return `${cleanBase} ${cleanAdd}`.trim();
    }

    function getCombinedTranscript() {
      return [finalTranscript, interimTranscript].filter(Boolean).join(" ").trim();
    }

    function commitInterimToFinal() {
      if (!interimTranscript) return false;
      finalTranscript = appendTranscriptSegment(finalTranscript, interimTranscript);
      interimTranscript = "";
      return true;
    }

    function clearRestartTimer() {
      if (restartTimer) {
        global.clearTimeout(restartTimer);
        restartTimer = null;
      }
    }

    function detachInstance(inst) {
      if (!inst) return;
      inst.onstart = null;
      inst.onresult = null;
      inst.onerror = null;
      inst.onend = null;
    }

    function launchInstance() {
      if (manualStop || active || starting) return false;
      starting = true;
      lastErrorCode = null;
      processedFinalCount = 0;

      try {
        const inst = new SpeechRecognitionCtor();
        inst.continuous = true;
        inst.interimResults = true;
        inst.maxAlternatives = 1;
        inst.lang = cb.lang || "en-IN";
        recognition = inst;

        inst.onstart = () => {
          starting = false;
          active = true;
          processedFinalCount = 0;
          if (!lastSpeechTimestamp) {
            lastSpeechTimestamp = Date.now();
          }
          console.debug("[VoxAI Speech] Recognition started", {
            lang: inst.lang,
            continuous: inst.continuous,
            interimResults: inst.interimResults,
            maxAlternatives: inst.maxAlternatives,
          });
          if (typeof cb.onStart === "function") cb.onStart();
        };

        inst.onresult = (event) => {
          lastSpeechTimestamp = Date.now();
          lastErrorCode = null;
          console.debug("[VoxAI Speech] Result event", {
            resultIndex: event.resultIndex,
            resultCount: event.results.length,
          });

          let nextInterim = "";
          for (let i = event.resultIndex; i < event.results.length; i += 1) {
            const res = event.results[i];
            const transcriptPart = (res && res[0] && res[0].transcript ? res[0].transcript : "").trim();
            const isFinal = Boolean(res && res.isFinal);
            console.debug("[VoxAI Speech] Result item", {
              index: i,
              resultIndex: event.resultIndex,
              isFinal,
            });
            if (!transcriptPart) continue;
            if (isFinal) {
              if (i >= processedFinalCount) {
                finalTranscript = appendTranscriptSegment(finalTranscript, transcriptPart);
                processedFinalCount = i + 1;
              }
            } else {
              nextInterim = appendTranscriptSegment(nextInterim, transcriptPart);
            }
          }

          interimTranscript = nextInterim;
          const combined = getCombinedTranscript();
          console.debug("[VoxAI Speech] Transcript update", {
            interimTranscript,
            finalTranscript,
          });
          if (typeof cb.onTranscript === "function") {
            cb.onTranscript({
              finalText: finalTranscript,
              interimText: interimTranscript,
              combined,
            });
          }
        };

        inst.onerror = (event) => {
          starting = false;
          const code = (event && event.error) || "unknown";
          lastErrorCode = code;
          console.warn("[VoxAI Speech] Recognition error", { code, manualStop });

          if (manualStop && code === "aborted") {
            return;
          }

          // Ignore transient "no-speech" timeouts while the user is still thinking
          // within the extended silence window; onend will safely restart recognition.
          if (code === "no-speech" && !manualStop) {
            const elapsedSilence = Date.now() - lastSpeechTimestamp;
            if (elapsedSilence < silenceTimeoutMs) {
              return;
            }
          }

          if (
            code === "not-allowed" ||
            code === "service-not-allowed" ||
            code === "audio-capture" ||
            code === "network"
          ) {
            manualStop = true;
            clearRestartTimer();
          }

          active = false;
          if (typeof cb.onError === "function") {
            cb.onError({ code, message: mapRecognitionError(code) });
          }
        };

        inst.onend = () => {
          starting = false;
          const wasActive = active;
          active = false;
          detachInstance(inst);
          if (recognition === inst) {
            recognition = null;
          }

          const promoted = commitInterimToFinal();
          if (promoted && typeof cb.onTranscript === "function") {
            cb.onTranscript({
              finalText: finalTranscript,
              interimText: "",
              combined: finalTranscript,
            });
          }

          const elapsedSilence = Date.now() - lastSpeechTimestamp;
          const shouldAutoRestart =
            !manualStop &&
            elapsedSilence < silenceTimeoutMs &&
            lastErrorCode !== "not-allowed" &&
            lastErrorCode !== "service-not-allowed" &&
            lastErrorCode !== "audio-capture" &&
            lastErrorCode !== "network";

          console.debug("[VoxAI Speech] Recognition ended", {
            manualStop,
            wasActive,
            shouldAutoRestart,
            lastErrorCode,
            finalTranscriptLength: finalTranscript.length,
          });

          if (shouldAutoRestart) {
            clearRestartTimer();
            restartTimer = global.setTimeout(() => {
              if (!manualStop && !active && !starting) {
                launchInstance();
              }
            }, 180);
            return;
          }

          if (typeof cb.onEnd === "function") {
            cb.onEnd({
              manualStop,
              wasActive,
              finalText: finalTranscript,
              timedOut: !manualStop && elapsedSilence >= silenceTimeoutMs,
            });
          }
        };

        inst.start();
        return true;
      } catch (err) {
        starting = false;
        active = false;
        console.error("[VoxAI Speech] Recognition launch failed", err);
        if (typeof cb.onError === "function") {
          cb.onError({
            code: "start-failed",
            message: "Could not start microphone recognition. Please wait a moment and try again.",
          });
        }
        return false;
      }
    }

    function start(existingText) {
      if (active || starting) return true;
      clearRestartTimer();
      finalTranscript = (existingText || "").trim();
      interimTranscript = "";
      processedFinalCount = 0;
      manualStop = false;
      lastSpeechTimestamp = Date.now();
      return launchInstance();
    }

    function stop() {
      manualStop = true;
      clearRestartTimer();
      commitInterimToFinal();
      if (!recognition) {
        active = false;
        starting = false;
        return getCombinedTranscript();
      }
      try {
        recognition.stop();
      } catch (err) {
        active = false;
        starting = false;
      }
      return getCombinedTranscript();
    }

    function isActive() {
      return active || starting;
    }

    function getTranscriptState() {
      return {
        finalText: finalTranscript,
        interimText: interimTranscript,
        combined: getCombinedTranscript(),
      };
    }

    function clearTranscript() {
      finalTranscript = "";
      interimTranscript = "";
      processedFinalCount = 0;
    }

    return {
      start,
      stop,
      isActive,
      getTranscriptState,
      clearTranscript,
    };
  }

  function isAudioCaptureSupported() {
    return Boolean(
      global.navigator &&
      global.navigator.mediaDevices &&
      typeof global.navigator.mediaDevices.getUserMedia === "function" &&
      (global.AudioContext || global.webkitAudioContext)
    );
  }

  function encodeWavBlob(chunks, sampleRate) {
    let totalLength = 0;
    for (let i = 0; i < chunks.length; i += 1) {
      totalLength += chunks[i].length;
    }
    if (totalLength === 0) return null;

    const buffer = new ArrayBuffer(44 + totalLength * 2);
    const view = new DataView(buffer);

    function writeStr(offset, str) {
      for (let i = 0; i < str.length; i += 1) {
        view.setUint8(offset + i, str.charCodeAt(i));
      }
    }

    writeStr(0, "RIFF");
    view.setUint32(4, 36 + totalLength * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, totalLength * 2, true);

    let offset = 44;
    for (let i = 0; i < chunks.length; i += 1) {
      const chunk = chunks[i];
      for (let j = 0; j < chunk.length; j += 1) {
        const s = Math.max(-1, Math.min(1, chunk[j]));
        view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
        offset += 2;
      }
    }
    return new Blob([view], { type: "audio/wav" });
  }

  function createWavAudioRecorder() {
    let stream = null;
    let audioCtx = null;
    let source = null;
    let processor = null;
    let chunks = [];
    let recording = false;
    let sampleRate = 16000;

    async function start() {
      if (recording || !isAudioCaptureSupported()) return false;
      try {
        stream = await global.navigator.mediaDevices.getUserMedia({ audio: true });
        const AudioCtx = global.AudioContext || global.webkitAudioContext;
        audioCtx = new AudioCtx();
        sampleRate = audioCtx.sampleRate || 16000;
        source = audioCtx.createMediaStreamSource(stream);
        processor = audioCtx.createScriptProcessor(4096, 1, 1);
        chunks = [];
        recording = true;

        processor.onaudioprocess = (event) => {
          if (!recording) return;
          const inputData = event.inputBuffer.getChannelData(0);
          chunks.push(new Float32Array(inputData));
        };

        source.connect(processor);
        processor.connect(audioCtx.destination);
        return true;
      } catch (err) {
        stop();
        return false;
      }
    }

    function stop() {
      recording = false;
      const wavBlob = encodeWavBlob(chunks, sampleRate);
      chunks = [];
      try {
        if (processor) processor.disconnect();
        if (source) source.disconnect();
        if (audioCtx) audioCtx.close();
        if (stream) {
          stream.getTracks().forEach((t) => t.stop());
        }
      } catch (err) {
      }
      processor = null;
      source = null;
      audioCtx = null;
      stream = null;
      return wavBlob;
    }

    return {
      start,
      stop,
      isRecording: () => recording,
    };
  }

  global.VoxSpeechService = {
    isSynthesisSupported,
    isRecognitionSupported,
    isAudioCaptureSupported,
    isSecureContextForMic,
    requestMicrophonePermission,
    getVoices,
    onVoicesChanged,
    speak,
    stopSpeaking,
    pauseSpeaking,
    resumeSpeaking,
    isSpeaking,
    isSpeechPaused,
    createRecognizer,
    createWavAudioRecorder,
  };
})(window);
