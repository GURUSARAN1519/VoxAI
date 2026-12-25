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
  const totalQuestions = parseInt(stageEl.dataset.sessionQuestions || "5", 10) || 5;

  const cfg = {
    role: stageEl.dataset.sessionRole || "Software Engineer",
    type: stageEl.dataset.sessionType || "Technical",
    difficulty: stageEl.dataset.sessionDifficulty || "Medium",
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

  const hasSession = Boolean(sessionId);
  let currentQuestion =
    hasSession && initialIndex < realQuestions.length
      ? realQuestions[initialIndex]
      : null;

  const roleBadge = document.getElementById("live-role-badge");
  const modeBadge = document.getElementById("live-mode-badge");
  const statusBadge = document.getElementById("live-status-badge");
  const counterEl = document.getElementById("live-question-counter");
  const answeredBadge = document.getElementById("live-answered-badge");
  const progressBar = document.getElementById("live-progress-bar");
  const timerEl = document.getElementById("live-timer");
  const timerRing = document.getElementById("live-timer-ring");
  const timerRingProgress = document.getElementById("live-timer-ring-progress");
  const questionBox = document.getElementById("live-question-box");
  const questionText = document.getElementById("live-question-text");
  const questionCategory = document.getElementById("live-question-category");
  const stateCaption = document.getElementById("live-state-caption");
  const compatBanner = document.getElementById("voice-compat-banner");
  const compatText = document.getElementById("voice-compat-text");
  const micErrorBanner = document.getElementById("mic-error-banner");
  const micErrorText = document.getElementById("mic-error-text");
  const questionLoadingBar = document.getElementById("question-loading-bar");
  const questionErrorBar = document.getElementById("question-error-bar");
  const questionErrorText = document.getElementById("question-error-text");
  const retryQuestionBtn = document.getElementById("btn-retry-question");

  const voiceSelect = document.getElementById("voice-select");
  const ttsPauseBtn = document.getElementById("btn-tts-pause-resume");
  const repeatBtn = document.getElementById("btn-repeat-question");

  const micBtn = document.getElementById("btn-mic-toggle");
  const startMicBtn = document.getElementById("btn-mic-start");
  const stopMicBtn = document.getElementById("btn-mic-stop");
  const micTitle = document.getElementById("mic-status-title");
  const micSub = document.getElementById("mic-status-sub");

  const pauseBtn = document.getElementById("btn-pause-resume");
  const endBtn = document.getElementById("btn-end-interview");
  const endConfirmBar = document.getElementById("end-confirm-bar");
  const endConfirmYesBtn = document.getElementById("btn-end-confirm-yes");
  const endConfirmCancelBtn = document.getElementById("btn-end-confirm-cancel");

  const transcriptEl = document.getElementById("live-transcript");
  const retryBtn = document.getElementById("btn-retry-answer");
  const clearBtn = document.getElementById("btn-clear-transcript");
  const submitBtn = document.getElementById("btn-submit-answer");
  const evalOverlay = document.getElementById("eval-loading-overlay");
  const evalOverlayTitle = document.getElementById("eval-overlay-title");
  const evalOverlayText = document.getElementById("eval-overlay-text");
  const evalRetryActions = document.getElementById("eval-retry-actions");
  const retryEvalBtn = document.getElementById("btn-retry-eval");

  if (roleBadge) roleBadge.textContent = cfg.role;
  if (modeBadge) modeBadge.textContent = `${cfg.type} • ${cfg.difficulty}`;

  const ANSWER_LIMIT_SECONDS = parseInt(stageEl.dataset.answerSeconds || "30", 10) || 30;
  const RING_CIRCUMFERENCE = 169.65;

  let secondsRemaining = ANSWER_LIMIT_SECONDS;
  let answerDeadlineMs = null;
  let answerStartedAtMs = null;
  let timerInterval = null;
  let isPaused = false;
  let isSubmitting = false;
  let isGeneratingQuestion = false;
  let currentState = "idle";
  let recognizer = null;
  let startingRecording = false;
  let wavRecorder = speech && speech.createWavAudioRecorder ? speech.createWavAudioRecorder() : null;
  let capturedWavBlob = null;

  const stateLabels = {
    idle: {
      badge: "Idle",
      cls: "badge-green",
      caption: hasSession
        ? "Preparing your next personalized question..."
        : "Configure an interview session to start a real-time interview.",
    },
    speaking: {
      badge: "AI Speaking",
      cls: "badge-green",
      caption: "AI interviewer is reading the question aloud. Your 60s timer starts after it finishes.",
    },
    listening: {
      badge: "Listening",
      cls: "badge-green",
      caption: "Your 60-second answer timer is active. Speak clearly or edit your transcript below.",
    },
    recording: {
      badge: "Recording",
      cls: "badge-green",
      caption: "Microphone active — speak your complete answer. Click Next Question when ready.",
    },
    processing: {
      badge: "Processing",
      cls: "badge-olive",
      caption: "Saving your answer and preparing the next step...",
    },
    completed: {
      badge: "Interview Completed",
      cls: "badge-green",
      caption: "Interview completed. Redirecting to results...",
    },
    error: {
      badge: "Microphone Issue",
      cls: "badge-error",
      caption: "Speech recognition interrupted. You can type your answer manually below.",
    },
  };

  function formatTime(secs) {
    const safeSecs = Math.max(0, secs);
    const m = Math.floor(safeSecs / 60);
    const s = safeSecs % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function updateTimerDisplay(secs) {
    const clamped = Math.max(0, Math.min(ANSWER_LIMIT_SECONDS, secs));
    if (timerEl) timerEl.textContent = formatTime(clamped);
    if (timerRingProgress) {
      const ratio = clamped / ANSWER_LIMIT_SECONDS;
      timerRingProgress.style.strokeDashoffset = String(RING_CIRCUMFERENCE * (1 - ratio));
    }
    if (timerRing) {
      timerRing.classList.remove("timer-warning", "timer-critical");
      if (clamped <= 5) {
        timerRing.classList.add("timer-critical");
      } else if (clamped <= 10) {
        timerRing.classList.add("timer-warning");
      }
    }
  }

  function stopAnswerTimer() {
    if (timerInterval) {
      clearInterval(timerInterval);
      timerInterval = null;
    }
    answerDeadlineMs = null;
  }

  function syncTimerFromDeadline() {
    if (!answerDeadlineMs || isPaused || isSubmitting || isGeneratingQuestion) return;
    const msLeft = answerDeadlineMs - Date.now();
    const secsLeft = Math.max(0, Math.ceil(msLeft / 1000));
    secondsRemaining = secsLeft;
    updateTimerDisplay(secsLeft);
    if (msLeft <= 0) {
      stopAnswerTimer();
      handleTimerExpired();
    }
  }

  function startAnswerTimer(durationSecs) {
    if (timerInterval && answerDeadlineMs) return;
    stopAnswerTimer();
    const total = typeof durationSecs === "number" ? durationSecs : ANSWER_LIMIT_SECONDS;
    secondsRemaining = total;
    if (!answerStartedAtMs) {
      answerStartedAtMs = Date.now();
    }
    answerDeadlineMs = Date.now() + total * 1000;
    updateTimerDisplay(total);
    timerInterval = setInterval(syncTimerFromDeadline, 250);
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      syncTimerFromDeadline();
    }
  });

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

  function showQuestionLoading(visible) {
    isGeneratingQuestion = visible;
    if (questionLoadingBar) {
      questionLoadingBar.style.display = visible ? "flex" : "none";
    }
    if (submitBtn) {
      submitBtn.disabled = visible || isSubmitting;
    }
  }

  function showQuestionError(message) {
    if (questionErrorBar && questionErrorText) {
      questionErrorText.textContent = message;
      questionErrorBar.style.display = "flex";
    }
  }

  function hideQuestionError() {
    if (questionErrorBar) {
      questionErrorBar.style.display = "none";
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

    const isRec = nextState === "recording";
    if (micBtn) micBtn.classList.toggle("is-recording", isRec);
    if (startMicBtn) startMicBtn.disabled = isRec || isGeneratingQuestion;
    if (stopMicBtn) stopMicBtn.disabled = !isRec;
    if (micTitle) {
      micTitle.textContent = isRec
        ? "Recording Answer..."
        : nextState === "speaking"
          ? "AI Speaking..."
          : "Microphone Standby";
    }
    if (micSub) {
      micSub.textContent = isRec
        ? "Live speech-to-text active (en-IN). Speak naturally."
        : nextState === "speaking"
          ? "Microphone will start automatically when AI finishes speaking."
          : "Click Start Mic to resume recording or edit your transcript.";
    }
  }

  function checkCompatibility() {
    if (!speech) return;
    const issues = [];
    if (!speech.isSynthesisSupported()) {
      issues.push("SpeechSynthesis is unavailable in this browser; read the question on screen.");
    }
    if (!speech.isRecognitionSupported()) {
      issues.push("Web Speech Recognition is unavailable in this browser (Chrome/Edge recommended); type your answer below.");
    }
    if (!speech.isSecureContextForMic()) {
      issues.push("Microphone requires HTTPS or localhost.");
    }
    if (issues.length > 0 && compatBanner && compatText) {
      compatText.textContent = issues.join(" ");
      compatBanner.style.display = "flex";
    }
  }

  function populateVoices() {
    if (!speech || !voiceSelect) return;
    const voices = speech.getVoices();
    const prevVal = voiceSelect.value;
    voiceSelect.innerHTML = '<option value="">Default System Voice</option>';
    voices.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = v.name;
      opt.textContent = `${v.name} (${v.lang})`;
      voiceSelect.appendChild(opt);
    });
    if (prevVal) voiceSelect.value = prevVal;
  }

  function updateSubmitButtonLabel() {
    if (!submitBtn) return;
    const currentNum = currentQuestion ? currentQuestion.order : Math.min(answeredCount + 1, totalQuestions);
    submitBtn.textContent = currentNum >= totalQuestions ? "Finish Interview" : "Next Question";
  }

  function renderCurrentQuestion() {
    if (!currentQuestion) return;
    const currentNum = currentQuestion.order || answeredCount + 1;
    const pct = Math.min(100, Math.round((currentNum / totalQuestions) * 100));

    if (questionBox) {
      questionBox.classList.add("is-transitioning");
      setTimeout(() => questionBox.classList.remove("is-transitioning"), 220);
    }

    if (questionText) questionText.textContent = `"${currentQuestion.text}"`;
    if (questionCategory) {
      questionCategory.textContent = `• ${currentQuestion.type} • ${currentQuestion.difficulty || cfg.difficulty}`;
    }
    if (counterEl) counterEl.textContent = `Question ${currentNum} / ${totalQuestions}`;
    if (answeredBadge) answeredBadge.textContent = `${answeredCount} Answered`;
    if (progressBar) progressBar.style.width = `${pct}%`;

    updateSubmitButtonLabel();
    updateTimerDisplay(ANSWER_LIMIT_SECONDS);
  }

  function updateTtsPauseLabel() {
    if (!ttsPauseBtn || !speech) return;
    ttsPauseBtn.textContent = speech.isSpeechPaused() ? "Resume Speech" : "Pause Speech";
  }

  function beginAnsweringPhase() {
    if (isPaused || isSubmitting || isGeneratingQuestion || !currentQuestion) return;
    if (!answerDeadlineMs) {
      answerStartedAtMs = Date.now();
      startAnswerTimer(ANSWER_LIMIT_SECONDS);
    }
    if (speech && speech.isRecognitionSupported()) {
      startRecording(false);
    } else {
      setLiveState("listening");
    }
  }

  function speakCurrentQuestion(autoStartAnswering) {
    if (!currentQuestion) return;
    const shouldAutoStart = autoStartAnswering !== false;

    if (shouldAutoStart) {
      stopAnswerTimer();
      stopRecording();
    }

    if (!speech || !speech.isSynthesisSupported()) {
      if (shouldAutoStart) beginAnsweringPhase();
      return;
    }

    setLiveState("speaking");
    speech.speak(currentQuestion.text, {
      voiceName: voiceSelect ? voiceSelect.value : "",
      onStart: () => {
        setLiveState("speaking");
        updateTtsPauseLabel();
      },
      onEnd: () => {
        updateTtsPauseLabel();
        if (shouldAutoStart && currentState === "speaking") {
          beginAnsweringPhase();
        }
      },
      onError: () => {
        updateTtsPauseLabel();
        if (shouldAutoStart) {
          beginAnsweringPhase();
        } else {
          setLiveState("listening");
        }
      },
    });
  }

  function initRecognizer() {
    if (!speech || !speech.isRecognitionSupported()) return;
    recognizer = speech.createRecognizer({
      lang: "en-IN",
      silenceTimeoutMs: Math.max(35000, ANSWER_LIMIT_SECONDS * 1000 + 5000),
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
      onEnd: ({ manualStop }) => {
        if (wavRecorder && wavRecorder.isRecording()) {
          const blob = wavRecorder.stop();
          if (blob) capturedWavBlob = blob;
        }
        if (manualStop && currentState === "recording") {
          setLiveState("listening");
        }
      },
    });
  }

  async function startRecording(clearExisting) {
    if (startingRecording || isPaused || isSubmitting || isGeneratingQuestion) return;
    if (speech && speech.isSpeaking()) {
      speech.stopSpeaking();
    }
    if (!answerDeadlineMs && currentQuestion) {
      answerStartedAtMs = Date.now();
      startAnswerTimer(ANSWER_LIMIT_SECONDS);
    }
    startingRecording = true;

    try {
      if (clearExisting && transcriptEl) {
        transcriptEl.value = "";
        capturedWavBlob = null;
        if (recognizer && recognizer.clearTranscript) recognizer.clearTranscript();
      }
      if (!recognizer) initRecognizer();
      if (!recognizer) {
        const msg = "SpeechRecognition is unavailable in this browser. Please type your answer below.";
        showMicError(msg);
        setLiveState("error");
        return;
      }

      if (speech && speech.requestMicrophonePermission) {
        const perm = await speech.requestMicrophonePermission();
        if (!perm.granted) {
          showMicError(perm.message);
          setLiveState("error");
          if (typeof showToast === "function") showToast(perm.message);
          return;
        }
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

  async function fetchNextQuestion() {
    if (!hasSession) return;
    hideQuestionError();
    showQuestionLoading(true);
    stopAnswerTimer();
    stopRecording();
    setLiveState("processing");

    const res = await postJson(`/interviews/${sessionId}/next-question`, {});
    showQuestionLoading(false);

    if (!res.ok) {
      setLiveState("idle");
      showQuestionError(
        (res.data && res.data.error) || "Unable to generate the next question. Please click Retry Question."
      );
      return;
    }

    if (res.data && res.data.completed && res.data.completion_url) {
      setLiveState("completed");
      window.location.href = res.data.completion_url;
      return;
    }

    if (res.data && res.data.question) {
      currentQuestion = res.data.question;
      answeredCount = typeof res.data.answered_count === "number" ? res.data.answered_count : answeredCount;
      capturedWavBlob = null;
      answerStartedAtMs = null;
      if (transcriptEl) transcriptEl.value = "";
      if (recognizer && recognizer.clearTranscript) recognizer.clearTranscript();
      renderCurrentQuestion();
      speakCurrentQuestion(true);
    }
  }

  async function submitCurrentAnswer(fromTimeout) {
    if (isSubmitting || isGeneratingQuestion || !currentQuestion) return;

    const rawText = transcriptEl ? transcriptEl.value.trim() : "";
    if (!rawText && !fromTimeout) {
      if (typeof showToast === "function") {
        showToast("Please record or type your answer before moving to the next question.");
      }
      return;
    }

    isSubmitting = true;
    stopAnswerTimer();
    if (speech) speech.stopSpeaking();
    stopRecording();

    if (submitBtn) submitBtn.disabled = true;
    setLiveState("processing");

    // Allow any pending SpeechRecognition final event to settle briefly before reading final text
    await new Promise((resolve) => setTimeout(resolve, 220));

    const finalAnswerText = transcriptEl ? transcriptEl.value.trim() : "";
    const isUnanswered = fromTimeout && !finalAnswerText;
    const durationSeconds = answerStartedAtMs
      ? Math.min(ANSWER_LIMIT_SECONDS, Math.max(1, Math.round((Date.now() - answerStartedAtMs) / 1000)))
      : ANSWER_LIMIT_SECONDS;

    let res;
    if (capturedWavBlob && finalAnswerText) {
      const fd = new FormData();
      fd.append("question_id", String(currentQuestion.id));
      fd.append("answer_text", finalAnswerText);
      fd.append("answer_duration", String(durationSeconds));
      fd.append("is_unanswered", isUnanswered ? "1" : "0");
      fd.append("audio_file", capturedWavBlob, `answer_${currentQuestion.id}.wav`);
      const response = await fetch(`/interviews/${sessionId}/answers`, {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
        body: fd,
      });
      const data = await response.json().catch(() => ({}));
      res = { ok: response.ok, status: response.status, data };
    } else {
      res = await postJson(`/interviews/${sessionId}/answers`, {
        question_id: currentQuestion.id,
        answer_text: finalAnswerText,
        answer_duration: durationSeconds,
        is_unanswered: isUnanswered,
      });
    }

    isSubmitting = false;
    if (submitBtn) submitBtn.disabled = false;

    if (!res.ok) {
      setLiveState("listening");
      if (typeof showToast === "function") {
        showToast((res.data && res.data.error) || "Failed to save answer. Your transcript is preserved—please retry.");
      }
      return;
    }

    answeredCount = (res.data && res.data.answered_count) || answeredCount + 1;
    capturedWavBlob = null;
    if (transcriptEl) transcriptEl.value = "";
    if (recognizer && recognizer.clearTranscript) recognizer.clearTranscript();

    if (res.data && res.data.all_answered) {
      await runAutoEvaluation();
      return;
    }

    await fetchNextQuestion();
  }

  async function runAutoEvaluation() {
    if (!hasSession) {
      setLiveState("completed");
      return;
    }
    stopAnswerTimer();
    stopRecording();
    if (speech) speech.stopSpeaking();
    setLiveState("processing");

    if (evalOverlay) evalOverlay.style.display = "block";
    if (evalOverlayTitle) evalOverlayTitle.textContent = "Evaluating Your Interview Answers...";
    if (evalOverlayText) {
      evalOverlayText.textContent =
        "Gemini AI is analyzing your answers for technical accuracy, relevance, and communication clarity. You will be redirected to your results automatically.";
    }
    if (evalRetryActions) evalRetryActions.style.display = "none";
    if (submitBtn) submitBtn.disabled = true;

    const response = await fetch(`/interviews/${sessionId}/evaluate`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({}),
    });
    const data = await response.json().catch(() => ({}));

    if (response.ok && data && data.redirect_url) {
      setLiveState("completed");
      window.location.href = data.redirect_url;
      return;
    }

    if (evalOverlayTitle) evalOverlayTitle.textContent = "AI Evaluation Paused";
    if (evalOverlayText) {
      evalOverlayText.textContent =
        (data && data.error) || "Gemini AI could not evaluate your answers right now. Your saved answers are safe—click Retry AI Evaluation.";
    }
    if (evalRetryActions) evalRetryActions.style.display = "flex";
  }

  function handleTimerExpired() {
    if (isSubmitting || isGeneratingQuestion) return;
    submitCurrentAnswer(true);
  }

  async function finalizeInterview() {
    stopAnswerTimer();
    stopRecording();
    if (speech) speech.stopSpeaking();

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
  updateTimerDisplay(ANSWER_LIMIT_SECONDS);
  checkCompatibility();
  populateVoices();
  if (speech) speech.onVoicesChanged(populateVoices);
  initRecognizer();

  if (hasSession) {
    if (currentQuestion) {
      renderCurrentQuestion();
      speakCurrentQuestion(true);
    } else {
      fetchNextQuestion();
    }
  } else {
    setLiveState("idle");
  }

  if (retryQuestionBtn) {
    retryQuestionBtn.addEventListener("click", fetchNextQuestion);
  }

  if (repeatBtn) {
    repeatBtn.addEventListener("click", () => speakCurrentQuestion(false));
  }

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
        stopAnswerTimer();
        if (speech && speech.isSpeaking()) speech.pauseSpeaking();
        setLiveState("idle");
      } else {
        if (speech && speech.isSpeechPaused()) {
          speech.resumeSpeaking();
        } else {
          startAnswerTimer(secondsRemaining > 0 ? secondsRemaining : ANSWER_LIMIT_SECONDS);
          setLiveState("listening");
        }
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

  if (clearBtn) {
    clearBtn.addEventListener("click", () => {
      if (transcriptEl) transcriptEl.value = "";
      capturedWavBlob = null;
      if (recognizer && recognizer.clearTranscript) recognizer.clearTranscript();
    });
  }

  if (retryBtn) {
    retryBtn.addEventListener("click", () => {
      stopRecording();
      startRecording(true);
    });
  }

  if (submitBtn) {
    submitBtn.addEventListener("click", () => submitCurrentAnswer(false));
  }

  if (retryEvalBtn) {
    retryEvalBtn.addEventListener("click", runAutoEvaluation);
  }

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
}
