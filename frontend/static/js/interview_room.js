document.addEventListener("DOMContentLoaded", () => {
  initPhase8InterviewRoom();
});

function initPhase8InterviewRoom() {
  const stageEl = document.querySelector(".studio-stage");
  const mascot = document.getElementById("live-mascot");
  const wave = document.getElementById("live-waveform");
  if (!stageEl || !mascot || !wave) return;

  const speech = window.VoxSpeechService;
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  const sessionId = stageEl.dataset.sessionId ? parseInt(stageEl.dataset.sessionId, 10) : null;
  const initialIndex = parseInt(stageEl.dataset.initialIndex || "0", 10) || 0;
  let answeredCount = parseInt(stageEl.dataset.answeredCount || "0", 10) || 0;

  let cfg = {
    role: stageEl.dataset.sessionRole || "Python Backend Developer",
    type: stageEl.dataset.sessionType || "Technical",
    difficulty: stageEl.dataset.sessionDifficulty || "Medium",
    duration: parseInt(stageEl.dataset.sessionDuration || "20", 10) || 20,
    questions: parseInt(stageEl.dataset.sessionQuestions || "5", 10) || 5,
  };

  let realQuestions = [];
  const questionsScript = document.getElementById("session-questions-data");
  if (questionsScript) {
    try {
      realQuestions = JSON.parse(questionsScript.textContent || "[]");
    } catch (err) {
      realQuestions = [];
    }
  }

  const hasSession = Boolean(sessionId && realQuestions.length > 0);
  const totalQuestions = hasSession ? realQuestions.length : cfg.questions;
  let currentIndex = hasSession ? Math.min(initialIndex, realQuestions.length - 1) : 0;

  const roleBadge = document.getElementById("live-role-badge");
  const modeBadge = document.getElementById("live-mode-badge");
  const statusBadge = document.getElementById("live-status-badge");
  const counterEl = document.getElementById("live-question-counter");
  const answeredBadge = document.getElementById("live-answered-badge");
  const progressBar = document.getElementById("live-progress-bar");
  const timerEl = document.getElementById("live-timer");
  const questionText = document.getElementById("live-question-text");
  const questionCategory = document.getElementById("live-question-category");
  const stateCaption = document.getElementById("live-state-caption");
  const compatBanner = document.getElementById("voice-compat-banner");
  const compatText = document.getElementById("voice-compat-text");
  const micErrorBanner = document.getElementById("mic-error-banner");
  const micErrorText = document.getElementById("mic-error-text");

  const voiceSelect = document.getElementById("voice-select");
  const ttsPauseBtn = document.getElementById("btn-tts-pause-resume");
  const repeatBtn = document.getElementById("btn-repeat-question");

  const micBtn = document.getElementById("btn-mic-toggle");
  const startMicBtn = document.getElementById("btn-mic-start");
  const stopMicBtn = document.getElementById("btn-mic-stop");
  const micTitle = document.getElementById("mic-status-title");
  const micSub = document.getElementById("mic-status-sub");

  const startBtn = document.getElementById("btn-start-interview");
  const pauseBtn = document.getElementById("btn-pause-resume");
  const skipBtn = document.getElementById("btn-skip-question");
  const endBtn = document.getElementById("btn-end-interview");
  const endConfirmBar = document.getElementById("end-confirm-bar");
  const endConfirmYesBtn = document.getElementById("btn-end-confirm-yes");
  const endConfirmCancelBtn = document.getElementById("btn-end-confirm-cancel");

  const transcriptEl = document.getElementById("live-transcript");
  const retryBtn = document.getElementById("btn-retry-answer");
  const clearBtn = document.getElementById("btn-clear-transcript");
  const submitBtn = document.getElementById("btn-submit-answer");

  if (roleBadge) roleBadge.textContent = cfg.role;
  if (modeBadge) modeBadge.textContent = `${cfg.type} • ${cfg.difficulty}`;

  let secondsRemaining = cfg.duration * 60;
  let timerInterval = null;
  let isPaused = false;
  let interviewStarted = false;
  let isSubmitting = false;
  let questionShownAt = Date.now();
  let currentState = "idle";
  let recognizer = null;
  let wavRecorder = speech && speech.createWavAudioRecorder ? speech.createWavAudioRecorder() : null;
  let capturedWavBlob = null;

  const stateLabels = {
    idle: {
      badge: "Idle",
      cls: "badge-green",
      caption: hasSession
        ? "Press Start Interview to begin voice playback and timer."
        : "No active session selected. Configure an interview to save real answers.",
    },
    speaking: {
      badge: "AI Speaking",
      cls: "badge-green",
      caption: "AI interviewer is reading the current question aloud...",
    },
    listening: {
      badge: "Listening",
      cls: "badge-green",
      caption: "Ready for your response. Start microphone recording or type below.",
    },
    recording: {
      badge: "Recording",
      cls: "badge-green",
      caption: "Listening via microphone... Speak clearly, then stop to review transcript.",
    },
    processing: {
      badge: "Saving Answer",
      cls: "badge-olive",
      caption: "Saving your answer transcript to the database...",
    },
    completed: {
      badge: "Interview Completed",
      cls: "badge-green",
      caption: "Interview completed. Redirecting to summary...",
    },
    error: {
      badge: "Microphone Issue",
      cls: "badge-error",
      caption: "Speech recognition unavailable or interrupted. Use manual transcript fallback below.",
    },
  };

  function formatTime(secs) {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function showMicError(message) {
    if (micErrorBanner && micErrorText) {
      micErrorText.textContent = message;
      micErrorBanner.style.display = "flex";
    }
  }

  function hideMicError() {
    if (micErrorBanner) {
      micErrorBanner.style.display = "none";
    }
  }

  function setLiveState(nextState) {
    currentState = nextState;
    mascot.dataset.state = nextState;
    wave.dataset.state = nextState;

    const meta = stateLabels[nextState] || stateLabels.idle;
    if (statusBadge) {
      statusBadge.className = `badge ${meta.cls}`;
      statusBadge.innerHTML = `<span class="badge-dot"></span> ${meta.badge}`;
    }
    if (stateCaption) stateCaption.textContent = meta.caption;

    document.querySelectorAll("[data-live-state]").forEach((pill) => {
      pill.classList.toggle("active", pill.dataset.liveState === nextState);
    });

    if (micBtn) {
      micBtn.classList.toggle("recording", nextState === "recording");
      micBtn.classList.toggle("error", nextState === "error");
    }
    if (startMicBtn && stopMicBtn) {
      const isRec = nextState === "recording";
      startMicBtn.disabled = isRec || !speech || !speech.isRecognitionSupported();
      stopMicBtn.disabled = !isRec;
    }
    if (micTitle && micSub) {
      if (nextState === "recording") {
        micTitle.textContent = "Recording Speech...";
        micSub.textContent = "Speak your answer aloud, then click Stop Recording";
      } else if (nextState === "error") {
        micTitle.textContent = "Microphone Unavailable";
        micSub.textContent = "You can still type or paste your answer in the transcript box";
      } else if (nextState === "speaking") {
        micTitle.textContent = "AI Interviewer Speaking";
        micSub.textContent = "Wait for question playback or click Start Mic to answer";
      } else {
        micTitle.textContent = "Microphone Standby";
        micSub.textContent =
          speech && speech.isRecognitionSupported()
            ? "Click Start Mic to record your spoken response"
            : "SpeechRecognition unsupported in this browser — type response below";
      }
    }
  }

  function currentQuestionObj() {
    if (!hasSession) return null;
    return realQuestions[currentIndex] || null;
  }

  function renderQuestion() {
    const qObj = currentQuestionObj();
    const displayNum = currentIndex + 1;
    if (counterEl) counterEl.textContent = `Question ${displayNum} / ${totalQuestions}`;
    if (answeredBadge) answeredBadge.textContent = `${answeredCount} Answered`;
    if (progressBar) {
      progressBar.style.width = `${Math.round((displayNum / Math.max(1, totalQuestions)) * 100)}%`;
    }
    if (qObj && questionText) {
      questionText.textContent = `"${qObj.text}"`;
    }
    if (qObj && questionCategory) {
      questionCategory.textContent = `${qObj.type} • ${qObj.difficulty}`;
    }
    if (submitBtn && qObj) {
      submitBtn.disabled = Boolean(qObj.answered);
      submitBtn.textContent = qObj.answered
        ? "Already Submitted"
        : displayNum === totalQuestions
          ? "Submit Final Answer"
          : "Submit Answer & Next";
    }
    questionShownAt = Date.now();
  }

  function populateVoices() {
    if (!voiceSelect || !speech || !speech.isSynthesisSupported()) return;
    const voices = speech.getVoices();
    const previous = voiceSelect.value;
    voiceSelect.innerHTML = "";
    const defaultOpt = document.createElement("option");
    defaultOpt.value = "";
    defaultOpt.textContent = voices.length ? "Default System Voice" : "No system voices detected";
    voiceSelect.appendChild(defaultOpt);

    voices.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = v.voiceURI;
      opt.textContent = `${v.name} (${v.lang})`;
      if (v.voiceURI === previous) opt.selected = true;
      voiceSelect.appendChild(opt);
    });
  }

  function updateTtsPauseLabel() {
    if (!ttsPauseBtn || !speech) return;
    if (!speech.isSynthesisSupported()) {
      ttsPauseBtn.disabled = true;
      return;
    }
    ttsPauseBtn.textContent = speech.isSpeechPaused() ? "Resume Speech" : "Pause Speech";
  }

  function speakCurrentQuestion() {
    const qObj = currentQuestionObj();
    const textToRead = qObj ? qObj.text : (questionText ? questionText.textContent.replace(/^"|"$/g, "") : "");
    if (!textToRead || !speech) return;

    if (!speech.isSynthesisSupported()) {
      setLiveState("listening");
      return;
    }

    if (recognizer && recognizer.isActive()) {
      recognizer.stop();
    }

    speech.speak(textToRead, {
      voiceURI: voiceSelect ? voiceSelect.value : "",
      onStart: () => {
        setLiveState("speaking");
        updateTtsPauseLabel();
      },
      onPause: () => {
        updateTtsPauseLabel();
      },
      onResume: () => {
        setLiveState("speaking");
        updateTtsPauseLabel();
      },
      onEnd: () => {
        if (currentState === "speaking") {
          setLiveState("listening");
        }
        updateTtsPauseLabel();
      },
      onError: (msg) => {
        if (typeof showToast === "function") showToast(msg);
        setLiveState("listening");
        updateTtsPauseLabel();
      },
    });
  }

  function startTimer() {
    if (timerInterval) return;
    timerInterval = setInterval(() => {
      if (!isPaused && secondsRemaining > 0) {
        secondsRemaining -= 1;
        if (timerEl) timerEl.textContent = formatTime(secondsRemaining);
        if (secondsRemaining === 0 && typeof showToast === "function") {
          showToast("Configured interview time elapsed. You may finish your answer or end the interview.");
        }
      }
    }, 1000);
  }

  function checkCompatibility() {
    if (!speech) return;
    const synthOk = speech.isSynthesisSupported();
    const recOk = speech.isRecognitionSupported();
    const secureOk = speech.isSecureContextForMic();
    const warnings = [];

    if (!recOk) {
      warnings.push(
        "SpeechRecognition is not supported in this browser (try Chrome or Edge for microphone speech-to-text). Manual typing fallback is enabled."
      );
      if (startMicBtn) startMicBtn.disabled = true;
      if (micBtn) micBtn.classList.add("error");
      showMicError(
        "Your browser does not support the Web Speech Recognition API. Type your answer directly in the transcript box."
      );
    } else if (!secureOk) {
      warnings.push("Microphone access requires HTTPS or localhost.");
    }

    if (!synthOk) {
      warnings.push("Text-to-Speech (SpeechSynthesis) is unavailable in this browser; questions will display on screen.");
      if (ttsPauseBtn) ttsPauseBtn.disabled = true;
      if (repeatBtn) repeatBtn.disabled = true;
    }

    if (warnings.length && compatBanner && compatText) {
      compatText.textContent = warnings.join(" ");
      compatBanner.style.display = "flex";
    }
  }

  function initRecognizer() {
    if (!speech || !speech.isRecognitionSupported()) return;
    recognizer = speech.createRecognizer({
      lang: "en-IN",
      silenceTimeoutMs: 45000,
      onStart: () => {
        hideMicError();
        setLiveState("recording");
      },
      onTranscript: ({ combined }) => {
        if (transcriptEl) {
          transcriptEl.value = combined;
        }
      },
      onError: ({ code, message }) => {
        if (wavRecorder && wavRecorder.isRecording()) {
          const blob = wavRecorder.stop();
          if (blob) capturedWavBlob = blob;
        }
        showMicError(message);
        setLiveState("error");
        if (typeof showToast === "function" && code !== "aborted") {
          showToast(message);
        }
      },
      onEnd: ({ manualStop, timedOut }) => {
        if (wavRecorder && wavRecorder.isRecording()) {
          const blob = wavRecorder.stop();
          if (blob) capturedWavBlob = blob;
        }
        const currentTranscript = transcriptEl ? transcriptEl.value.trim() : "";
        if ((manualStop || timedOut) && !currentTranscript) {
          const retryMsg =
            "No speech was captured in your transcript. Please check your microphone, click Start Mic, and speak clearly—or type your answer below.";
          showMicError(retryMsg);
          if (typeof showToast === "function") {
            showToast(retryMsg);
          }
        }
        if (currentState === "recording") {
          setLiveState("listening");
        }
      },
    });
  }

  let startingRecording = false;

  async function startRecording(clearFirst) {
    if (startingRecording || (recognizer && recognizer.isActive())) {
      return;
    }
    if (!speech || !speech.isRecognitionSupported() || !recognizer) {
      showMicError("SpeechRecognition is unavailable in this browser. Please type your answer manually.");
      setLiveState("error");
      return;
    }
    if (!speech.isSecureContextForMic()) {
      showMicError("Microphone access requires HTTPS or localhost.");
      setLiveState("error");
      return;
    }

    startingRecording = true;
    speech.stopSpeaking();

    try {
      const perm = await speech.requestMicrophonePermission();
      if (!perm.granted) {
        showMicError(perm.message);
        setLiveState("error");
        if (typeof showToast === "function") showToast(perm.message);
        return;
      }

      hideMicError();
      if (clearFirst && transcriptEl) {
        transcriptEl.value = "";
        capturedWavBlob = null;
      }
      if (wavRecorder && !wavRecorder.isRecording()) {
        await wavRecorder.start();
      }
      recognizer.start(transcriptEl ? transcriptEl.value : "");
    } finally {
      startingRecording = false;
    }
  }

  function stopRecording() {
    if (recognizer) {
      const combined = recognizer.stop();
      if (transcriptEl && combined) {
        transcriptEl.value = combined;
      }
    }
    if (wavRecorder && wavRecorder.isRecording()) {
      const blob = wavRecorder.stop();
      if (blob) capturedWavBlob = blob;
    }
    if (currentState === "recording") {
      setLiveState("listening");
    }
  }

  async function postJson(url, bodyObj) {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify(bodyObj || {}),
    });
    const data = await response.json().catch(() => ({}));
    return { ok: response.ok, status: response.status, data };
  }

  async function handleStartInterview() {
    if (!hasSession) {
      isPaused = false;
      startTimer();
      speakCurrentQuestion();
      return;
    }

    if (startBtn) {
      startBtn.disabled = true;
      startBtn.textContent = "Starting...";
    }
    const res = await postJson(`/interviews/${sessionId}/start`, {});
    if (!res.ok) {
      if (startBtn) {
        startBtn.disabled = false;
        startBtn.textContent = "Start Interview";
      }
      if (res.data && res.data.redirect_url) {
        window.location.href = res.data.redirect_url;
        return;
      }
      if (typeof showToast === "function") {
        showToast((res.data && res.data.error) || "Unable to start interview session.");
      }
      return;
    }

    interviewStarted = true;
    isPaused = false;
    if (startBtn) {
      startBtn.textContent = "In Progress";
      startBtn.disabled = true;
    }
    startTimer();
    speakCurrentQuestion();
  }

  async function handleSubmitAnswer() {
    if (isSubmitting) return;
    const text = transcriptEl ? transcriptEl.value.trim() : "";
    if (!text) {
      if (typeof showToast === "function") {
        showToast("Please record or type your answer before submitting.");
      }
      return;
    }

    stopRecording();
    if (speech) speech.stopSpeaking();

    if (!hasSession) {
      if (currentIndex + 1 < totalQuestions) {
        currentIndex += 1;
        if (transcriptEl) transcriptEl.value = "";
        renderQuestion();
        speakCurrentQuestion();
      } else {
        setLiveState("completed");
      }
      return;
    }

    const qObj = currentQuestionObj();
    if (!qObj) return;

    isSubmitting = true;
    if (submitBtn) submitBtn.disabled = true;
    setLiveState("processing");

    const durationSeconds = Math.max(1, Math.round((Date.now() - questionShownAt) / 1000));
    let res;
    if (capturedWavBlob) {
      const fd = new FormData();
      fd.append("question_id", String(qObj.id));
      fd.append("answer_text", text);
      fd.append("answer_duration", String(durationSeconds));
      fd.append("audio_file", capturedWavBlob, `answer_${qObj.id}.wav`);
      const response = await fetch(`/interviews/${sessionId}/answers`, {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
        body: fd,
      });
      const data = await response.json().catch(() => ({}));
      res = { ok: response.ok, status: response.status, data };
    } else {
      res = await postJson(`/interviews/${sessionId}/answers`, {
        question_id: qObj.id,
        answer_text: text,
        answer_duration: durationSeconds,
      });
    }
    capturedWavBlob = null;

    isSubmitting = false;

    if (!res.ok) {
      if (submitBtn) submitBtn.disabled = false;
      setLiveState("listening");
      if (typeof showToast === "function") {
        showToast((res.data && res.data.error) || "Could not save your answer.");
      }
      return;
    }

    qObj.answered = true;
    answeredCount = res.data.answered_count || answeredCount + 1;

    if (res.data.all_answered) {
      if (timerInterval) clearInterval(timerInterval);
      setLiveState("completed");
      window.location.href = res.data.completion_url;
      return;
    }

    // Advance to the next unanswered question
    const nextUnanswered = realQuestions.findIndex((q, idx) => idx > currentIndex && !q.answered);
    const anyUnanswered = realQuestions.findIndex((q) => !q.answered);
    currentIndex = nextUnanswered !== -1 ? nextUnanswered : (anyUnanswered !== -1 ? anyUnanswered : currentIndex + 1);

    if (transcriptEl) transcriptEl.value = "";
    renderQuestion();
    speakCurrentQuestion();
  }

  async function finalizeInterview() {
    stopRecording();
    if (speech) speech.stopSpeaking();
    if (timerInterval) clearInterval(timerInterval);

    if (!hasSession) {
      setLiveState("completed");
      return;
    }

    const res = await postJson(`/interviews/${sessionId}/complete`, {});
    if (res.ok && res.data && res.data.redirect_url) {
      setLiveState("completed");
      window.location.href = res.data.redirect_url;
    } else if (typeof showToast === "function") {
      showToast((res.data && res.data.error) || "Could not complete interview.");
    }
  }

  // Initialize room
  if (timerEl) timerEl.textContent = formatTime(secondsRemaining);
  checkCompatibility();
  populateVoices();
  if (speech) speech.onVoicesChanged(populateVoices);
  initRecognizer();
  renderQuestion();
  setLiveState("idle");

  if (startBtn) startBtn.addEventListener("click", handleStartInterview);
  if (repeatBtn) repeatBtn.addEventListener("click", speakCurrentQuestion);

  if (ttsPauseBtn && speech) {
    ttsPauseBtn.addEventListener("click", () => {
      if (speech.isSpeechPaused()) {
        speech.resumeSpeaking();
      } else if (speech.isSpeaking()) {
        speech.pauseSpeaking();
      }
      updateTtsPauseLabel();
    });
  }

  if (pauseBtn) {
    pauseBtn.addEventListener("click", () => {
      isPaused = !isPaused;
      pauseBtn.textContent = isPaused ? "Resume" : "Pause";
      if (isPaused) {
        stopRecording();
        if (speech && speech.isSpeaking()) speech.pauseSpeaking();
        setLiveState("idle");
      } else {
        if (speech && speech.isSpeechPaused()) speech.resumeSpeaking();
        else setLiveState("listening");
      }
      updateTtsPauseLabel();
    });
  }

  if (micBtn) {
    micBtn.addEventListener("click", () => {
      if (recognizer && recognizer.isActive()) stopRecording();
      else startRecording(false);
    });
  }
  if (startMicBtn) startMicBtn.addEventListener("click", () => startRecording(false));
  if (stopMicBtn) stopMicBtn.addEventListener("click", stopRecording);

  if (clearBtn && transcriptEl) {
    clearBtn.addEventListener("click", () => {
      stopRecording();
      transcriptEl.value = "";
      setLiveState("listening");
    });
  }

  if (retryBtn) {
    retryBtn.addEventListener("click", () => {
      stopRecording();
      startRecording(true);
    });
  }

  if (skipBtn) {
    skipBtn.addEventListener("click", () => {
      stopRecording();
      if (speech) speech.stopSpeaking();
      if (currentIndex + 1 < totalQuestions) {
        currentIndex += 1;
        if (transcriptEl) transcriptEl.value = "";
        renderQuestion();
        speakCurrentQuestion();
      } else if (endConfirmBar) {
        endConfirmBar.style.display = "flex";
      }
    });
  }

  if (submitBtn) submitBtn.addEventListener("click", handleSubmitAnswer);

  if (endBtn && endConfirmBar) {
    endBtn.addEventListener("click", () => {
      endConfirmBar.style.display = "flex";
    });
  }
  if (endConfirmCancelBtn && endConfirmBar) {
    endConfirmCancelBtn.addEventListener("click", () => {
      endConfirmBar.style.display = "none";
    });
  }
  if (endConfirmYesBtn) {
    endConfirmYesBtn.addEventListener("click", finalizeInterview);
  }

  window.addEventListener("beforeunload", () => {
    stopRecording();
    if (speech) speech.stopSpeaking();
  });
}
