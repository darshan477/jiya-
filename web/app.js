(() => {
  const avatarRig = document.getElementById("avatarRig");
  const auraRing = document.getElementById("auraRing");
  const blinkOverlay = document.getElementById("blinkOverlay");
  const statusText = document.getElementById("statusText");
  const transcriptLabel = document.getElementById("transcriptLabel");
  const transcriptText = document.getElementById("transcriptText");
  const micBtn = document.getElementById("micBtn");
  const micBtnLabel = document.getElementById("micBtnLabel");
  const speakInput = document.getElementById("speakInput");
  const speakBtn = document.getElementById("speakBtn");
  const stateButtons = document.querySelectorAll(".state-btn");
  const sprites = new Map(
    Array.from(document.querySelectorAll(".sprite")).map((el) => [el.dataset.sprite, el])
  );

  const STATE_LABELS = {
    idle: "Idle — Ready",
    listening: "Listening to you...",
    thinking: "Thinking...",
    talking: "Speaking...",
    happy: "Happy!"
  };

  let currentState = "idle";
  let lipSyncTimer = null;
  let audioLevel = 0;
  let micActive = false;
  let audioCtx = null;
  let analyser = null;
  let micStream = null;
  let recognition = null;
  let activeAudio = null;
  let assistantName = "Jiya";
  let serverTtsAvailable = false;

  async function refreshStatus() {
    try {
      const res = await fetch("/api/status");
      if (!res.ok) return;
      const info = await res.json();
      assistantName = info.name || "Jiya";
      serverTtsAvailable = Boolean(info.tts_available);
      const modeTag = info.is_remote ? "Cloud AI" : "Local";
      statusText.textContent = `${assistantName} — ${modeTag} Ready`;
      STATE_LABELS.idle = `${assistantName} — ${modeTag} Ready`;
      transcriptLabel.textContent = assistantName;
    } catch (_) {
      // Static file mode fallback
    }
  }
  refreshStatus();

  // --- Sprite & State Management ---
  function showSprite(name) {
    const target = sprites.has(name) ? name : "idle";
    sprites.forEach((img, key) => {
      img.classList.toggle("active", key === target);
    });
  }

  function stopLipSync() {
    if (lipSyncTimer) {
      clearInterval(lipSyncTimer);
      lipSyncTimer = null;
    }
  }

  function startLipSync() {
    stopLipSync();
    const mouthFrames = ["talking", "idle", "talking", "listening"];
    let idx = 0;
    showSprite("talking");
    lipSyncTimer = setInterval(() => {
      if (currentState !== "talking") {
        stopLipSync();
        return;
      }
      // Natural speech cadence: alternate open/half-open/closed
      idx = (idx + 1) % mouthFrames.length;
      const frame = Math.random() < 0.18 ? "idle" : mouthFrames[idx];
      showSprite(frame);
    }, 135);
  }

  function setState(newState, subtitle) {
    if (!STATE_LABELS[newState]) newState = "idle";
    currentState = newState;
    avatarRig.dataset.state = newState;
    statusText.textContent = STATE_LABELS[newState];

    stateButtons.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.state === newState);
    });

    if (subtitle) {
      transcriptText.textContent = subtitle;
    }

    if (newState === "talking") {
      startLipSync();
    } else {
      stopLipSync();
      showSprite(newState);
    }
  }

  // --- Natural Blinking Loop ---
  function scheduleBlink() {
    const delay = 2400 + Math.random() * 3400;
    setTimeout(() => {
      if (currentState !== "happy") {
        blinkOverlay.classList.add("blinking");
        setTimeout(() => blinkOverlay.classList.remove("blinking"), 110);
      }
      scheduleBlink();
    }, delay);
  }
  scheduleBlink();

  // --- Speech Synthesis (Local Kokoro/SAPI5 first, Web Speech fallback) ---
  function speakWithBrowser(clean) {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(clean);
      const voices = window.speechSynthesis.getVoices();
      const preferred =
        voices.find((v) => /aria|jenny|zira|samantha|google.*female|natural/i.test(v.name)) ||
        voices.find((v) => v.lang.startsWith("en")) ||
        voices[0];
      if (preferred) utter.voice = preferred;
      utter.rate = 1.03;
      utter.pitch = 1.08;

      utter.onstart = () => {
        transcriptLabel.textContent = assistantName;
        setState("talking", clean);
      };
      utter.onend = () => {
        setState("happy", clean);
        setTimeout(() => {
          if (currentState === "happy") {
            setState(micActive ? "listening" : "idle");
          }
        }, 1400);
      };
      utter.onerror = () => {
        setState(micActive ? "listening" : "idle");
      };
      window.speechSynthesis.speak(utter);
    } else {
      transcriptLabel.textContent = assistantName;
      setState("talking", clean);
      setTimeout(() => setState(micActive ? "listening" : "idle"), Math.max(1800, clean.length * 60));
    }
  }

  async function speak(text) {
    const clean = (text || "").trim();
    if (!clean) return;

    if (activeAudio) {
      try { activeAudio.pause(); } catch (_) {}
      activeAudio = null;
    }

    if (serverTtsAvailable && clean.length <= 1000) {
      try {
        setState("thinking", clean);
        const res = await fetch("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: clean }),
        });
        if (res.ok) {
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const audio = new Audio(url);
          activeAudio = audio;
          audio.onplay = () => {
            transcriptLabel.textContent = assistantName;
            setState("talking", clean);
          };
          audio.onended = () => {
            URL.revokeObjectURL(url);
            activeAudio = null;
            setState("happy", clean);
            setTimeout(() => {
              if (currentState === "happy") {
                setState(micActive ? "listening" : "idle");
              }
            }, 1400);
          };
          audio.onerror = () => {
            URL.revokeObjectURL(url);
            activeAudio = null;
            speakWithBrowser(clean);
          };
          await audio.play();
          return;
        }
      } catch (_) {
        // Fall back to browser speech synthesis below
      }
    }
    speakWithBrowser(clean);
  }

  // --- Send User Message to Jiya Backend ---
  async function sendToJiya(userText) {
    const clean = (userText || "").trim();
    if (!clean) return;
    transcriptLabel.textContent = "You";
    setState("thinking", clean);

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean }),
      });
      if (res.ok) {
        const data = await res.json();
        const reply = (data.reply || "").trim();
        const toSpeak = (data.speak_text || reply).trim();
        transcriptLabel.textContent = assistantName;
        if (toSpeak) {
          await speak(toSpeak);
          if (reply && reply !== toSpeak) {
            transcriptText.textContent = reply;
          }
        } else {
          setState("happy", reply || "Done!");
          setTimeout(() => {
            if (currentState === "happy") setState(micActive ? "listening" : "idle");
          }, 1400);
        }
        return;
      }
    } catch (_) {
      // Static-only fallback if /api/chat isn't running
    }

    const fallback = generateReply(clean);
    speak(fallback);
  }

  // --- Simple Built-in Voice Assistant Brain ---
  function generateReply(userText) {
    const q = userText.toLowerCase();
    if (/hello|hi|hey/.test(q)) {
      return "Hey there! I'm online and listening. How can I help you today?";
    }
    if (/how are you/.test(q)) {
      return "I'm feeling great and ready to assist you!";
    }
    if (/time/.test(q)) {
      return `The current time is ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.`;
    }
    if (/date|day/.test(q)) {
      return `Today is ${new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}.`;
    }
    if (/thank/.test(q)) {
      return "You're very welcome! Let me know whenever you need anything else.";
    }
    return `I heard you say: "${userText}". You can connect your own AI backend to my AvatarController to answer anything!`;
  }

  // --- Live Microphone & Speech Recognition ---
  async function startVoiceMode() {
    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const source = audioCtx.createMediaStreamSource(micStream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);

      micActive = true;
      micBtn.classList.add("active");
      micBtnLabel.textContent = "Stop Voice";
      transcriptLabel.textContent = "You";
      setState("listening", "Go ahead, I'm listening...");

      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (SpeechRec) {
        recognition = new SpeechRec();
        recognition.continuous = true;
        recognition.interimResults = true;
        recognition.lang = "en-US";

        recognition.onresult = (event) => {
          const last = event.results[event.results.length - 1];
          const text = last[0].transcript.trim();
          transcriptLabel.textContent = "You";
          transcriptText.textContent = text;

          if (last.isFinal && text.length > 0) {
            sendToJiya(text);
          }
        };

        recognition.onerror = (e) => {
          if (e.error !== "no-speech") {
            console.warn("SpeechRecognition error:", e.error);
          }
        };

        recognition.onend = () => {
          if (micActive) {
            try { recognition.start(); } catch (_) {}
          }
        };

        recognition.start();
      }
    } catch (err) {
      alert("Microphone access was denied or unavailable. You can still test reactions using the buttons below!");
      stopVoiceMode();
    }
  }

  function stopVoiceMode() {
    micActive = false;
    micBtn.classList.remove("active");
    micBtnLabel.textContent = "Start Voice";
    if (recognition) {
      try { recognition.stop(); } catch (_) {}
      recognition = null;
    }
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
    }
    if (audioCtx) {
      audioCtx.close().catch(() => {});
      audioCtx = null;
      analyser = null;
    }
    setState("idle", "Voice mode paused.");
  }

  micBtn.addEventListener("click", () => {
    if (micActive) stopVoiceMode();
    else startVoiceMode();
  });

  speakBtn.addEventListener("click", () => {
    sendToJiya(speakInput.value);
    speakInput.value = "";
  });

  speakInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      sendToJiya(speakInput.value);
      speakInput.value = "";
    }
  });

  stateButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      setState(btn.dataset.state);
    });
  });

  // --- Audio Waveform & Aura Visualizer ---
  const waveCanvas = document.getElementById("waveform");
  const wCtx = waveCanvas.getContext("2d");
  const freqData = new Uint8Array(128);

  function renderWaveform(time) {
    wCtx.clearRect(0, 0, waveCanvas.width, waveCanvas.height);

    if (analyser && micActive && currentState === "listening") {
      analyser.getByteFrequencyData(freqData);
      let sum = 0;
      for (let i = 0; i < 32; i++) sum += freqData[i];
      audioLevel = Math.min(1, sum / (32 * 140));
    } else if (currentState === "talking") {
      audioLevel = 0.35 + 0.45 * Math.abs(Math.sin(time * 0.018)) * Math.abs(Math.cos(time * 0.009));
    } else if (currentState === "thinking") {
      audioLevel = 0.12 + 0.08 * Math.sin(time * 0.005);
    } else {
      audioLevel *= 0.88;
    }

    auraRing.style.opacity = (0.18 + audioLevel * 0.45).toFixed(2);
    auraRing.style.transform = `translate(-50%, -54%) scale(${(1 + audioLevel * 0.08).toFixed(3)})`;

    const bars = 28;
    const barW = 5;
    const gap = (waveCanvas.width - bars * barW) / (bars - 1);
    const midY = waveCanvas.height / 2;

    const color =
      currentState === "listening" ? "#4ade80" :
      currentState === "thinking" ? "#a78bfa" :
      currentState === "happy" ? "#f472b6" : "#5ce1ff";

    wCtx.fillStyle = color;
    for (let i = 0; i < bars; i++) {
      const centerDist = Math.abs(i - bars / 2) / (bars / 2);
      const envelope = 1 - centerDist * 0.65;
      const wave = Math.sin(time * 0.01 + i * 0.45) * 0.5 + 0.5;
      const h = Math.max(4, (4 + audioLevel * 38 * wave) * envelope);
      const x = i * (barW + gap);
      wCtx.beginPath();
      wCtx.roundRect(x, midY - h / 2, barW, h, 3);
      wCtx.fill();
    }

    requestAnimationFrame(renderWaveform);
  }
  requestAnimationFrame(renderWaveform);

  // --- Starfield Background ---
  const starCanvas = document.getElementById("starfield");
  const sCtx = starCanvas.getContext("2d");
  let stars = [];

  function initStars() {
    starCanvas.width = window.innerWidth;
    starCanvas.height = window.innerHeight;
    stars = Array.from({ length: 90 }, () => ({
      x: Math.random() * starCanvas.width,
      y: Math.random() * starCanvas.height,
      r: Math.random() * 1.5 + 0.4,
      a: Math.random(),
      s: Math.random() * 0.012 + 0.004
    }));
  }

  function renderStars() {
    sCtx.clearRect(0, 0, starCanvas.width, starCanvas.height);
    for (const st of stars) {
      st.a += st.s;
      const alpha = 0.25 + 0.55 * Math.abs(Math.sin(st.a));
      sCtx.fillStyle = `rgba(210, 235, 255, ${alpha.toFixed(2)})`;
      sCtx.beginPath();
      sCtx.arc(st.x, st.y, st.r, 0, Math.PI * 2);
      sCtx.fill();
    }
    requestAnimationFrame(renderStars);
  }

  window.addEventListener("resize", initStars);
  initStars();
  renderStars();

  // Public API for connecting your own voice assistant backend (Python/Node/WebSocket)
  window.AvatarController = {
    setState,
    speak,
    getState: () => currentState
  };
})();
