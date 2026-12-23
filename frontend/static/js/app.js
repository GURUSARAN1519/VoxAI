document.addEventListener("DOMContentLoaded", () => {
  initMobileNav();
  initSidebar();
  initTabs();
  initHeroStage();
  initAuthForms();
  initResumeUpload();
  initInterviewConfigure();
  initQuestionGenerationForm();
  initAnalyticsCharts();
  initMentorPage();
  initHistoryFilter();
  initReportsPage();
  initSettingsForms();
});

function showToast(message) {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.innerHTML = '<span style="width:8px;height:8px;border-radius:50%;background:var(--accent-primary);flex-shrink:0;"></span><span></span>';
  toast.querySelector("span:last-child").textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.remove();
  }, 3200);
}

function initMobileNav() {
  const toggleBtn = document.getElementById("mobile-nav-toggle");
  const drawer = document.getElementById("mobile-drawer");
  if (!toggleBtn || !drawer) return;

  toggleBtn.addEventListener("click", () => {
    const isOpen = drawer.classList.toggle("open");
    toggleBtn.setAttribute("aria-expanded", String(isOpen));
  });
}

function initSidebar() {
  const sidebar = document.getElementById("app-sidebar");
  const toggleBtn = document.getElementById("sidebar-toggle-btn");
  const backdrop = document.getElementById("sidebar-backdrop");
  if (!sidebar || !toggleBtn || !backdrop) return;

  const closeSidebar = () => {
    sidebar.classList.remove("open");
    backdrop.classList.remove("open");
  };

  toggleBtn.addEventListener("click", () => {
    sidebar.classList.toggle("open");
    backdrop.classList.toggle("open");
  });

  backdrop.addEventListener("click", closeSidebar);
}

function initTabs() {
  document.querySelectorAll("[data-tab-group]").forEach((group) => {
    const groupName = group.dataset.tabGroup;
    const buttons = group.querySelectorAll("[data-tab-target]");
    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.dataset.tabTarget;
        buttons.forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");

        buttons.forEach((b) => {
          const panel = document.getElementById(b.dataset.tabTarget);
          if (!panel) return;
          const isMatch = b.dataset.tabTarget === targetId;
          panel.classList.toggle("active", isMatch);
          if (groupName === "settings-tabs") {
            panel.style.display = isMatch ? "block" : "none";
          }
        });
      });
    });
  });
}

function initHeroStage() {
  const mascot = document.getElementById("hero-mascot");
  const wave = document.getElementById("hero-waveform");
  const badge = document.getElementById("hero-state-badge");
  const caption = document.getElementById("hero-state-caption");
  const pills = document.querySelectorAll("[data-hero-state]");
  if (!mascot || !wave || !pills.length) return;

  const stateMeta = {
    idle: {
      label: "Idle",
      text: '"Ready when you are. Click Start Interview to begin a tailored mock session."'
    },
    speaking: {
      label: "AI Speaking",
      text: '"Walk me through your REST API caching strategy from your latest Python project."'
    },
    listening: {
      label: "Listening",
      text: '"Listening for your response... Speak naturally at your own pace."'
    },
    recording: {
      label: "Recording",
      text: '"Capturing live response transcript in real time..."'
    },
    processing: {
      label: "Processing",
      text: '"Evaluating technical depth, clarity, and follow-up question context..."'
    }
  };

  pills.forEach((pill) => {
    pill.addEventListener("click", () => {
      const state = pill.dataset.heroState;
      const info = stateMeta[state] || stateMeta.idle;
      pills.forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      mascot.dataset.state = state;
      wave.dataset.state = state;
      if (badge) {
        badge.innerHTML = '<span class="badge-dot"></span> ' + info.label;
      }
      if (caption) {
        caption.textContent = info.text;
      }
    });
  });
}

function initAuthForms() {
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.dataset.togglePassword);
      if (!input) return;
      input.type = input.type === "password" ? "text" : "password";
    });
  });

  const signupPassword = document.getElementById("signup-password");
  const strengthFill = document.getElementById("signup-strength-fill");
  const strengthLabel = document.getElementById("signup-strength-label");
  if (signupPassword && strengthFill && strengthLabel) {
    signupPassword.addEventListener("input", () => {
      const val = signupPassword.value;
      let score = 0;
      if (val.length >= 8) score += 1;
      if (/[A-Z]/.test(val)) score += 1;
      if (/[0-9]/.test(val)) score += 1;
      if (/[^A-Za-z0-9]/.test(val)) score += 1;

      const widths = ["0%", "28%", "55%", "80%", "100%"];
      const colors = ["transparent", "#FF4D4F", "#F5B700", "#9CCD18", "#4DF600"];
      const labels = [
        "Use 8+ characters with numbers and symbols.",
        "Weak password — add uppercase letters and numbers.",
        "Fair password — add numbers or special characters.",
        "Good password strength.",
        "Strong password."
      ];
      strengthFill.style.width = widths[score];
      strengthFill.style.backgroundColor = colors[score];
      strengthLabel.textContent = labels[score];
    });
  }

  const loginForm = document.getElementById("login-form");
  if (loginForm) {
    loginForm.addEventListener("submit", (e) => {
      const email = document.getElementById("login-email").value.trim();
      const pw = document.getElementById("login-password").value;
      if (!email || !pw) {
        e.preventDefault();
        showToast("Please enter both email and password.");
        return;
      }
      const btn = document.getElementById("login-submit-btn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Signing in...";
      }
    });
  }

  const signupForm = document.getElementById("signup-form");
  if (signupForm) {
    signupForm.addEventListener("submit", (e) => {
      const name = document.getElementById("signup-name").value.trim();
      const email = document.getElementById("signup-email").value.trim();
      const pw = document.getElementById("signup-password").value;
      const confirm = document.getElementById("signup-confirm").value;
      const terms = document.getElementById("signup-terms");

      if (name.length < 2) {
        e.preventDefault();
        showToast("Please enter your full name (at least 2 characters).");
        return;
      }
      if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        e.preventDefault();
        showToast("Please enter a valid email address.");
        return;
      }
      if (pw.length < 8) {
        e.preventDefault();
        showToast("Password must be at least 8 characters long.");
        return;
      }
      if (pw !== confirm) {
        e.preventDefault();
        showToast("Passwords do not match.");
        return;
      }
      if (terms && !terms.checked) {
        e.preventDefault();
        showToast("Please accept the terms and conditions to continue.");
        return;
      }
      const btn = document.getElementById("signup-submit-btn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Creating account...";
      }
    });
  }

  const forgotForm = document.getElementById("forgot-form");
  if (forgotForm) {
    forgotForm.addEventListener("submit", (e) => {
      const email = document.getElementById("forgot-email").value.trim();
      if (!email) {
        e.preventDefault();
        showToast("Please enter your registered email address.");
        return;
      }
      const btn = document.getElementById("forgot-submit-btn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Sending...";
      }
    });
  }
}

function initResumeUpload() {
  const form = document.getElementById("resume-upload-form");
  const dropzone = document.getElementById("resume-dropzone");
  const fileInput = document.getElementById("resume-file-input");
  const browseBtn = document.getElementById("resume-browse-btn");
  const statusBox = document.getElementById("resume-file-status");
  const submitBtn = document.getElementById("resume-upload-submit");

  if (dropzone && fileInput && browseBtn && statusBox) {
    const showStatus = (label, message) => {
      statusBox.style.display = "flex";
      statusBox.textContent = "";
      const span = document.createElement("span");
      const strong = document.createElement("strong");
      strong.textContent = label + " ";
      span.appendChild(strong);
      span.appendChild(document.createTextNode(message));
      statusBox.appendChild(span);
    };

    const validateSelectedFile = (file) => {
      if (!file) return false;
      const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
      if (!isPdf) {
        showStatus("Invalid file type:", "Please select a .pdf resume file.");
        showToast("Only PDF files are allowed.");
        return false;
      }
      if (file.size > 5 * 1024 * 1024) {
        showStatus("File too large:", "Maximum allowed size is 5 MB.");
        showToast("File exceeds 5 MB limit.");
        return false;
      }
      const sizeKb = Math.max(1, Math.round(file.size / 1024));
      showStatus("Selected PDF:", `${file.name} (${sizeKb} KB) — ready to upload and analyze.`);
      return true;
    };

    browseBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      fileInput.click();
    });
    dropzone.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => validateSelectedFile(fileInput.files[0]));

    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      const dropped = e.dataTransfer.files[0];
      if (validateSelectedFile(dropped) && typeof DataTransfer !== "undefined") {
        const dt = new DataTransfer();
        dt.items.add(dropped);
        fileInput.files = dt.files;
      }
    });

    if (form) {
      form.addEventListener("submit", (e) => {
        const file = fileInput.files[0];
        if (!validateSelectedFile(file)) {
          e.preventDefault();
          return;
        }
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = "Uploading & Analyzing...";
        }
      });
    }
  }
}

function initInterviewConfigure() {
  const form = document.getElementById("configure-form");
  if (!form) return;

  const expInput = document.getElementById("cfg-experience-input");
  const typeInput = document.getElementById("cfg-type-input");
  const diffInput = document.getElementById("cfg-difficulty-input");

  const state = {
    experience: expInput ? expInput.value : "Fresher (0-1 yr)",
    type: typeInput ? typeInput.value : "Technical",
    difficulty: diffInput ? diffInput.value : "Medium"
  };

  const roleInput = document.getElementById("cfg-role");
  const durationSelect = document.getElementById("cfg-duration");
  const questionsSelect = document.getElementById("cfg-questions");
  const resumeSelect = document.getElementById("cfg-resume-select");

  const updateBlueprint = () => {
    const sRole = document.getElementById("summary-role");
    const sExp = document.getElementById("summary-experience");
    const sType = document.getElementById("summary-type");
    const sDiff = document.getElementById("summary-difficulty");
    const sTiming = document.getElementById("summary-timing");
    const sResume = document.getElementById("summary-resume");

    if (sRole) sRole.textContent = roleInput.value.trim() || "Custom Role";
    if (sExp) sExp.textContent = state.experience;
    if (sType) sType.textContent = state.type;
    if (sDiff) sDiff.textContent = state.difficulty;
    if (sTiming) sTiming.textContent = `${durationSelect.value}m • ${questionsSelect.value} Qs`;
    if (sResume && resumeSelect) {
      const selectedOption = resumeSelect.options[resumeSelect.selectedIndex];
      sResume.textContent = resumeSelect.value ? selectedOption.text : "None";
    }
  };

  document.querySelectorAll("[data-option-group]").forEach((group) => {
    const key = group.dataset.optionGroup;
    const tiles = group.querySelectorAll(".option-tile");
    tiles.forEach((tile) => {
      tile.addEventListener("click", () => {
        tiles.forEach((t) => t.classList.remove("selected"));
        tile.classList.add("selected");
        state[key] = tile.dataset.value;
        if (key === "experience" && expInput) expInput.value = tile.dataset.value;
        if (key === "type" && typeInput) typeInput.value = tile.dataset.value;
        if (key === "difficulty" && diffInput) diffInput.value = tile.dataset.value;
        updateBlueprint();
      });
    });
  });

  const rolePresets = document.querySelectorAll("[data-role-preset]");
  rolePresets.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (roleInput) {
        roleInput.value = btn.dataset.rolePreset;
      }
      rolePresets.forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      updateBlueprint();
    });
  });

  if (roleInput && rolePresets.length) {
    roleInput.addEventListener("input", () => {
      const val = roleInput.value.trim();
      rolePresets.forEach((p) => {
        p.classList.toggle("active", p.dataset.rolePreset === val);
      });
    });
  }

  [roleInput, durationSelect, questionsSelect, resumeSelect].forEach((el) => {
    if (el) el.addEventListener("input", updateBlueprint);
    if (el) el.addEventListener("change", updateBlueprint);
  });

  form.addEventListener("submit", () => {
    const config = {
      role: roleInput.value.trim() || "Python Backend Developer",
      experience: state.experience,
      type: state.type,
      difficulty: state.difficulty,
      duration: parseInt(durationSelect.value, 10) || 20,
      questions: parseInt(questionsSelect.value, 10) || 5
    };
    sessionStorage.setItem("voxai_interview_cfg", JSON.stringify(config));
  });
}

function initQuestionGenerationForm() {
  const form = document.getElementById("generate-questions-form");
  const btn = document.getElementById("btn-generate-questions");
  if (!form || !btn) return;

  form.addEventListener("submit", () => {
    btn.disabled = true;
    btn.textContent = "Generating Questions...";
    const mascot = document.getElementById("prep-mascot");
    if (mascot) {
      mascot.dataset.state = "processing";
    }
  });
}

function initAnalyticsCharts() {
  const dataScript = document.getElementById("analytics-data");
  if (!dataScript || typeof window.Chart === "undefined") return;

  let metrics = null;
  try {
    metrics = JSON.parse(dataScript.textContent || "null");
  } catch (err) {
    return;
  }
  if (!metrics || !metrics.has_data) return;

  const gridColor = "rgba(41, 45, 38, 0.85)";
  const tickColor = "#9E9E9E";

  const trendCanvas = document.getElementById("chart-trend");
  if (trendCanvas) {
    new window.Chart(trendCanvas, {
      type: "line",
      data: {
        labels: metrics.trend_labels.length ? metrics.trend_labels : ["Latest"],
        datasets: [
          {
            label: "Session Score (%)",
            data: metrics.trend_scores.length ? metrics.trend_scores : [metrics.overall],
            borderColor: "#4DF600",
            backgroundColor: "rgba(77, 246, 0, 0.14)",
            fill: true,
            tension: 0.3,
            pointBackgroundColor: "#4DF600",
            pointRadius: 5,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          y: { min: 0, max: 100, grid: { color: gridColor }, ticks: { color: tickColor } },
          x: { grid: { color: gridColor }, ticks: { color: tickColor } },
        },
        plugins: { legend: { labels: { color: "#FDFDFD" } } },
      },
    });
  }

  const barsCanvas = document.getElementById("chart-bars");
  if (barsCanvas) {
    new window.Chart(barsCanvas, {
      type: "bar",
      data: {
        labels: ["Technical", "Relevance", "Conceptual", "Completeness", "Communication", "Grammar"],
        datasets: [
          {
            label: "Average (%)",
            data: [
              metrics.technical,
              metrics.relevance,
              metrics.conceptual,
              metrics.completeness,
              metrics.communication,
              metrics.grammar,
            ],
            backgroundColor: ["#4DF600", "#9CCD18", "#399F01", "#4DF600", "#9CCD18", "#399F01"],
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          y: { min: 0, max: 100, grid: { color: gridColor }, ticks: { color: tickColor } },
          x: { grid: { display: false }, ticks: { color: tickColor } },
        },
        plugins: { legend: { display: false } },
      },
    });
  }

  const radarCanvas = document.getElementById("chart-radar");
  if (radarCanvas) {
    new window.Chart(radarCanvas, {
      type: "radar",
      data: {
        labels: ["Technical", "Relevance", "Conceptual", "Problem Solving", "Completeness", "Communication"],
        datasets: [
          {
            label: "Candidate Profile",
            data: [
              metrics.technical,
              metrics.relevance,
              metrics.conceptual,
              metrics.problem_solving,
              metrics.completeness,
              metrics.communication,
            ],
            borderColor: "#4DF600",
            backgroundColor: "rgba(77, 246, 0, 0.18)",
            pointBackgroundColor: "#4DF600",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          r: {
            min: 0,
            max: 100,
            grid: { color: gridColor },
            angleLines: { color: gridColor },
            pointLabels: { color: tickColor },
            ticks: { display: false },
          },
        },
        plugins: { legend: { labels: { color: "#FDFDFD" } } },
      },
    });
  }

  const doughnutCanvas = document.getElementById("chart-doughnut");
  if (doughnutCanvas) {
    new window.Chart(doughnutCanvas, {
      type: "doughnut",
      data: {
        labels: ["Completed Sessions", "Pending / Configured"],
        datasets: [
          {
            data: [metrics.completed_sessions, Math.max(0, metrics.pending_sessions)],
            backgroundColor: ["#4DF600", "#394335"],
            borderColor: "#171A15",
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#FDFDFD" } } },
      },
    });
  }
}

function initMentorPage() {
  const checks = document.querySelectorAll(".roadmap-check");
  const progressBadge = document.getElementById("roadmap-progress-badge");
  if (checks.length && progressBadge) {
    const updateCount = () => {
      const done = Array.from(checks).filter((c) => c.checked).length;
      progressBadge.textContent = `${done} / ${checks.length} Done`;
    };
    checks.forEach((c) => c.addEventListener("change", updateCount));
    updateCount();
  }

  const goalSelect = document.getElementById("mentor-goal-select");
  if (goalSelect) {
    goalSelect.addEventListener("change", () => {
      showToast(`Preview switched to ${goalSelect.options[goalSelect.selectedIndex].text} track.`);
    });
  }
}

function initHistoryFilter() {
  const searchInput = document.getElementById("history-search");
  const filterBtns = document.querySelectorAll("[data-history-filter]");
  const table = document.getElementById("history-table");
  const emptyEl = document.getElementById("history-empty");
  if (!table) return;

  let activeType = "all";
  const rows = Array.from(table.querySelectorAll("tbody tr"));

  const applyFilter = () => {
    const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
    let visible = 0;
    rows.forEach((row) => {
      const rowType = row.dataset.type || "";
      const rowRole = row.dataset.role || row.textContent.toLowerCase();
      const matchType = activeType === "all" || rowType === activeType;
      const matchSearch = !q || rowRole.includes(q);
      const show = matchType && matchSearch;
      row.style.display = show ? "" : "none";
      if (show) visible += 1;
    });
    if (emptyEl) emptyEl.style.display = visible === 0 ? "block" : "none";
  };

  if (searchInput) {
    searchInput.addEventListener("input", applyFilter);
  }
  filterBtns.forEach((btn) => {
    if (btn.tagName === "A") return;
    btn.addEventListener("click", () => {
      filterBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeType = btn.dataset.historyFilter;
      applyFilter();
    });
  });
}

function initReportsPage() {
  const printBtn = document.getElementById("btn-print-report");
  if (printBtn) {
    printBtn.addEventListener("click", () => window.print());
  }

  const downloadBtn = document.getElementById("btn-download-jspdf");
  const payloadScript = document.getElementById("report-payload-data");
  if (!downloadBtn || !payloadScript) return;

  downloadBtn.addEventListener("click", () => {
    if (!window.jspdf || !window.jspdf.jsPDF) {
      showToast("PDF library failed to load. Please use Print View instead.");
      return;
    }

    let data = null;
    try {
      data = JSON.parse(payloadScript.textContent || "null");
    } catch (err) {
      showToast("Could not read report data.");
      return;
    }
    if (!data) return;

    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ unit: "pt", format: "a4" });
    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    const margin = 44;
    const maxWidth = pageWidth - margin * 2;
    let y = 50;

    const writeWrapped = (text, fontSize, isBold) => {
      doc.setFont("helvetica", isBold ? "bold" : "normal");
      doc.setFontSize(fontSize);
      const lines = doc.splitTextToSize(String(text || ""), maxWidth);
      for (const line of lines) {
        if (y > pageHeight - 50) {
          doc.addPage();
          y = 50;
        }
        doc.text(line, margin, y);
        y += fontSize + 5;
      }
    };

    writeWrapped("VoxAI — Interview Performance Report", 18, true);
    y += 4;
    writeWrapped(`Candidate: ${data.candidate_name} (${data.candidate_email})`, 11, false);
    writeWrapped(`Role: ${data.job_role} | Type: ${data.interview_type} | Difficulty: ${data.difficulty}`, 11, false);
    writeWrapped(`Date: ${data.date} | Duration: ${data.duration} mins | Status: ${data.status}`, 11, false);
    y += 8;

    if (data.eval_summary) {
      const s = data.eval_summary;
      writeWrapped(
        `Overall Score: ${s.overall_score}% | Technical: ${s.technical_score}% | Relevance: ${s.relevance_score}% | Completeness: ${s.completeness_score}% | Communication (Transcript): ${s.communication_score}%`,
        11,
        true
      );
      y += 8;
    }

    writeWrapped("Questions, Answers & Feedback", 13, true);
    y += 4;
    (data.qa_items || []).forEach((item) => {
      writeWrapped(`Q${item.order} (${item.type}): ${item.question}`, 11, true);
      writeWrapped(`Answer: ${item.answer}`, 10, false);
      if (item.score !== null && item.score !== undefined) {
        writeWrapped(`Score: ${item.score}%`, 10, true);
      }
      if (item.feedback) {
        writeWrapped(`Feedback: ${item.feedback}`, 10, false);
      }
      y += 6;
    });

    if (data.strengths && data.strengths.length) {
      writeWrapped("Strengths", 12, true);
      data.strengths.forEach((st) => writeWrapped(`- ${st}`, 10, false));
      y += 6;
    }
    if (data.weaknesses && data.weaknesses.length) {
      writeWrapped("Areas to Improve", 12, true);
      data.weaknesses.forEach((wk) => writeWrapped(`- ${wk}`, 10, false));
    }

    const safeRole = (data.job_role || "interview").replace(/[^a-z0-9]+/gi, "_").toLowerCase();
    doc.save(`voxai_report_${safeRole}.pdf`);
    showToast("PDF report downloaded.");
  });
}

function initSettingsForms() {
  document.querySelectorAll(".settings-demo-form").forEach((form) => {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      showToast("Settings UI preview saved (backend persistence added in Phase 3 & 4).");
    });
  });
}
