/**
 * Jarvis Web Client
 * Connects to Pipecat server via Daily WebRTC for real-time voice conversation.
 */

const STATE = {
    IDLE: "idle",
    LISTENING: "listening",
    PROCESSING: "processing",
    SPEAKING: "speaking",
    ERROR: "error",
    DISCONNECTED: "disconnected",
};

const ACCESS_TOKEN_KEY = "jarvis_access_token";

let callObject = null;
let appToken = "";
let sessionToken = localStorage.getItem("jarvis_session") || "";
/** Set after /connect when Daily join is deferred (needs a user gesture). */
let pendingDailyCreds = null;

function persistAccessToken(token) {
    try {
        localStorage.setItem(ACCESS_TOKEN_KEY, token);
    } catch (e) {
        console.warn("Jarvis: could not persist access token", e);
    }
}
let currentState = STATE.DISCONNECTED;
let isAutoMode = false;
let micEnabled = false;
/** Track whether the server-side bot participant is in the Daily room. */
let botParticipantId = null;

// DOM references
const authOverlay = document.getElementById("auth-overlay");
const authTokenInput = document.getElementById("auth-token");
const authBtn = document.getElementById("auth-btn");
const authError = document.getElementById("auth-error");
const voiceGate = document.getElementById("voice-gate");
const voiceGateBtn = document.getElementById("voice-gate-btn");
const voiceGateError = document.getElementById("voice-gate-error");
const connectionStatus = document.getElementById("connection-status");
const messagesDiv = document.getElementById("messages");
const liveSTT = document.getElementById("live-stt");
const talkBtn = document.getElementById("talk-btn");
const talkLabel = document.getElementById("talk-label");
const autoToggle = document.getElementById("auto-toggle");
const statusBar = document.getElementById("status-bar");
const textInput = document.getElementById("text-input");
const sendBtn = document.getElementById("send-btn");
const transcript = document.getElementById("transcript");

// ---- Auth ----

authBtn.addEventListener("click", handleAuth);
authTokenInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") handleAuth();
});

voiceGateBtn.addEventListener("click", async () => {
    if (!pendingDailyCreds) return;

    voiceGateBtn.disabled = true;
    voiceGateError.hidden = true;
    updateConnectionStatus("connecting");

    try {
        await joinDailyMeeting(pendingDailyCreds.room_url, pendingDailyCreds.token);
        pendingDailyCreds = null;
        voiceGate.hidden = true;
    } catch (err) {
        voiceGateError.textContent = err.message || "Voice connection failed";
        voiceGateError.hidden = false;
        updateConnectionStatus("disconnected");
    } finally {
        voiceGateBtn.disabled = false;
    }
});

async function handleAuth() {
    appToken = authTokenInput.value.trim();
    if (!appToken) return;

    authBtn.disabled = true;
    authBtn.textContent = "Connecting...";
    authError.hidden = true;

    try {
        await connectToJarvis();
        authOverlay.hidden = true;
    } catch (err) {
        authError.textContent = err.message || "Connection failed";
        authError.hidden = false;
        authBtn.disabled = false;
        authBtn.textContent = "Connect";
    }
}

// ---- Connection ----

async function fetchConnectSession() {
    updateConnectionStatus("connecting");

    const params = new URLSearchParams({ token: appToken });
    if (sessionToken) params.set("session", sessionToken);

    const resp = await fetch(`/connect?${params}`, { method: "POST" });
    if (!resp.ok) {
        const data = await resp.json().catch(() => ({}));
        const err = new Error(data.error || `HTTP ${resp.status}`);
        err.status = resp.status;
        throw err;
    }

    const { room_url, token, session_token } = await resp.json();
    persistAccessToken(appToken);
    sessionToken = session_token;
    localStorage.setItem("jarvis_session", sessionToken);

    return { room_url, token };
}

async function joinDailyMeeting(room_url, token) {
    if (typeof Daily === "undefined") {
        throw new Error("Daily client failed to load. Check your network or ad blockers.");
    }

    if (callObject) {
        try {
            await callObject.destroy();
        } catch (_) {
            /* ignore */
        }
        callObject = null;
        botParticipantId = null;
    }

    callObject = Daily.createCallObject({
        audioSource: true,
        videoSource: false,
    });

    callObject.on("joined-meeting", onJoined);
    callObject.on("left-meeting", onLeft);
    callObject.on("error", onError);
    callObject.on("track-started", onTrackStarted);
    callObject.on("app-message", onAppMessage);
    callObject.on("participant-joined", onParticipantJoined);
    callObject.on("participant-left", onParticipantLeft);

    await callObject.join({ url: room_url, token });
}

/**
 * @param {{ deferJoin?: boolean }} [options] - If true, only calls /connect; Daily join waits for voice-gate tap (required after reload / no user gesture).
 */
async function connectToJarvis(options = {}) {
    const deferJoin = options.deferJoin === true;
    try {
        const { room_url, token } = await fetchConnectSession();
        if (deferJoin) {
            pendingDailyCreds = { room_url, token };
            voiceGate.hidden = false;
            voiceGateError.hidden = true;
            updateConnectionStatus("disconnected");
            statusBar.textContent = "Tap Connect voice to enable microphone";
            return;
        }
        pendingDailyCreds = null;
        voiceGate.hidden = true;
        await joinDailyMeeting(room_url, token);
    } catch (err) {
        pendingDailyCreds = null;
        voiceGate.hidden = true;
        throw err;
    }
}

function onJoined() {
    updateConnectionStatus("connected");
    setState(STATE.IDLE);
    talkBtn.disabled = false;
    statusBar.textContent = "Ready — hold the button to talk";

    // Start with mic off (push-to-talk mode)
    callObject.setLocalAudio(false);

    // Check if bot is already in the room (it may have joined before us)
    const participants = callObject.participants();
    for (const [id, p] of Object.entries(participants)) {
        if (!p.local) {
            botParticipantId = p.session_id || id;
            break;
        }
    }
    // If bot hasn't joined yet, start a poller to wait for it
    if (!botParticipantId) {
        waitForBot();
    }
}

/**
 * Poll briefly for the bot to join after we connect.
 * The participant-joined event should catch it, but this is a safety net.
 */
function waitForBot() {
    let attempts = 0;
    const interval = setInterval(() => {
        attempts++;
        if (botParticipantId || !callObject || attempts > 30) {
            clearInterval(interval);
            return;
        }
        const participants = callObject.participants();
        for (const [id, p] of Object.entries(participants)) {
            if (!p.local) {
                botParticipantId = p.session_id || id;
                console.log("Bot detected via polling:", botParticipantId);
                clearInterval(interval);
                return;
            }
        }
    }, 500);
}

function onLeft() {
    botParticipantId = null;
    updateConnectionStatus("disconnected");
    setState(STATE.DISCONNECTED);
    talkBtn.disabled = false; // keep enabled so user can trigger reconnect
    talkLabel.textContent = "Hold to Reconnect";
    statusBar.textContent = "Disconnected — tap to reconnect";
}

function onParticipantJoined(event) {
    if (event.participant?.local) return;
    botParticipantId = event.participant?.session_id || true;
    console.log("Bot participant joined:", botParticipantId);
}

function onParticipantLeft(event) {
    if (event.participant?.local) return;
    console.log("Bot participant left:", event.participant?.session_id);
    botParticipantId = null;

    // Bot left while we're still in the room — connection is effectively dead
    if (callObject && callObject.meetingState() === "joined-meeting") {
        console.warn("Bot left the room — marking connection as stale");
        if (micEnabled) {
            callObject.setLocalAudio(false);
            micEnabled = false;
        }
        updateConnectionStatus("disconnected");
        setState(STATE.DISCONNECTED);
        talkBtn.disabled = false;
        talkLabel.textContent = "Hold to Reconnect";
        statusBar.textContent = "Session expired — hold button to reconnect";
    }
}

/** True when a reconnect attempt is already in flight. */
let reconnecting = false;

/**
 * Re-establish the Daily session using the stored access token and session id.
 * Returns true on success, false on failure.
 */
async function reconnectSession() {
    if (reconnecting) return false;
    reconnecting = true;
    try {
        updateConnectionStatus("connecting");
        statusBar.textContent = "Reconnecting...";
        talkBtn.disabled = true;
        await connectToJarvis();
        return true;
    } catch (err) {
        console.error("Reconnect failed:", err);
        addMessage("error", `Reconnect failed: ${err.message || "unknown"}`);
        updateConnectionStatus("error");
        statusBar.textContent = "Reconnect failed — try again";
        talkBtn.disabled = false;
        return false;
    } finally {
        reconnecting = false;
    }
}

/** Check whether the Daily call is connected and the bot is present. */
function isConnected() {
    if (!callObject) return false;
    if (callObject.meetingState() !== "joined-meeting") return false;
    if (!botParticipantId) return false;
    return true;
}

function onError(event) {
    console.error("Daily error:", event);
    addMessage("error", `Connection error: ${event.errorMsg || "unknown"}`);
    updateConnectionStatus("error");
}

function onTrackStarted(event) {
    if (event.participant?.local) return;
    if (event.track?.kind !== "audio") return;

    // Create audio element for bot output
    let audio = document.getElementById("bot-audio");
    if (!audio) {
        audio = document.createElement("audio");
        audio.id = "bot-audio";
        audio.autoplay = true;
        document.body.appendChild(audio);
    }
    audio.srcObject = new MediaStream([event.track]);

    setState(STATE.SPEAKING);
    statusBar.textContent = "Jarvis is speaking";
    if (!isAutoMode) talkLabel.textContent = "Hold to Talk";
}

let currentBotMessage = null; // accumulates streaming bot_text chunks

function onAppMessage(event) {
    // Handle messages from the Pipecat server (transcripts, status updates)
    if (event.fromId === "local") return;

    const data = event.data;
    if (!data) return;

    if (data.type === "transcription") {
        // Live STT partial
        liveSTT.textContent = data.text;
        liveSTT.hidden = false;
    } else if (data.type === "transcription_final") {
        liveSTT.hidden = true;
        addMessage("user", data.text);
        setState(STATE.PROCESSING);
        statusBar.textContent = "Processing...";
    } else if (data.type === "bot_text") {
        // Accumulate streaming text chunks into one message bubble
        if (!currentBotMessage) {
            currentBotMessage = addMessage("assistant", data.text);
        } else {
            currentBotMessage.firstChild.textContent += data.text;
        }
    } else if (data.type === "bot_speaking_start") {
        setState(STATE.SPEAKING);
        statusBar.textContent = "Jarvis is speaking";
        if (!isAutoMode) talkLabel.textContent = "Hold to Talk";
    } else if (data.type === "bot_speaking_end") {
        // Finalize the current bot message
        currentBotMessage = null;
        saveTranscript();
        setState(STATE.IDLE);
        statusBar.textContent = "Ready";
        if (!isAutoMode) talkLabel.textContent = "Hold to Talk";
    }
}

// ---- Push-to-Talk ----

talkBtn.addEventListener("mousedown", startTalking);
talkBtn.addEventListener("mouseup", stopTalking);
talkBtn.addEventListener("mouseleave", stopTalking);
talkBtn.addEventListener("touchstart", (e) => { e.preventDefault(); startTalking(); });
talkBtn.addEventListener("touchend", (e) => { e.preventDefault(); stopTalking(); });

async function startTalking() {
    if (talkBtn.disabled) return;
    if (isAutoMode) return; // In auto mode, mic is always on

    // Reconnect if the session has gone stale
    if (!isConnected()) {
        // Reconnect is async — user will have released the button by the time
        // it finishes. Just reconnect and let them press again.
        reconnectSession();
        return;
    }

    callObject.setLocalAudio(true);
    micEnabled = true;
    setState(STATE.LISTENING);
    talkLabel.textContent = "Listening...";
    statusBar.textContent = "Listening...";
}

function stopTalking() {
    if (!callObject || isAutoMode) return;

    callObject.setLocalAudio(false);
    micEnabled = false;

    if (currentState === STATE.LISTENING) {
        setState(STATE.PROCESSING);
        talkLabel.textContent = "Hold to Talk";
        statusBar.textContent = "Processing...";

        // Reset to idle after a short delay if no response
        setTimeout(() => {
            if (currentState === STATE.PROCESSING) {
                setState(STATE.IDLE);
                statusBar.textContent = "Ready";
            }
        }, 15000);
    }
}

// ---- Auto Mode Toggle ----

autoToggle.addEventListener("change", () => {
    isAutoMode = autoToggle.checked;
    if (!callObject) return;

    if (isAutoMode) {
        callObject.setLocalAudio(true);
        micEnabled = true;
        talkBtn.disabled = true;
        talkLabel.textContent = "Auto Listening";
        statusBar.textContent = "Auto mode — speak anytime";
    } else {
        callObject.setLocalAudio(false);
        micEnabled = false;
        talkBtn.disabled = false;
        talkLabel.textContent = "Hold to Talk";
        statusBar.textContent = "Ready";
        setState(STATE.IDLE);
    }
});

// ---- Text Input ----

sendBtn.addEventListener("click", sendTextMessage);
textInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendTextMessage();
    }
});

// Hardcoded stop/pause keywords — must stay in sync with server/processors/interrupt.py
const STOP_RE = /\b(quiet|stop|shut up|be quiet|hush|enough|that'?s enough|stop talking|stop stop|silence|shh+|cancel|never\s?mind|okay okay|alright alright|I got it|knock it off)\b/i;
const PAUSE_RE = /\b(wait|hold on|one moment|pause|hang on|one sec(ond)?)\b/i;

async function sendTextMessage() {
    const text = textInput.value.trim();
    if (!text) return;

    textInput.value = "";

    // Reconnect if the session has gone stale
    if (!isConnected()) {
        const ok = await reconnectSession();
        if (!ok) {
            // Put the text back so the user doesn't lose it
            textInput.value = text;
            return;
        }
    }

    // Stop/pause commands: send to server for pipeline interruption, reset UI immediately
    if (STOP_RE.test(text) || PAUSE_RE.test(text)) {
        addMessage("user", text);
        callObject.sendAppMessage({ type: "text_input", text: text }, "*");
        currentBotMessage = null;
        setState(STATE.IDLE);
        statusBar.textContent = "Ready";
        return;
    }

    addMessage("user", text);

    // Send as app message to the pipecat server
    callObject.sendAppMessage({ type: "text_input", text: text }, "*");
    setState(STATE.PROCESSING);
    statusBar.textContent = "Processing...";
}

// ---- UI Helpers ----

function setState(state) {
    currentState = state;

    talkBtn.classList.remove("listening", "processing", "speaking");
    if (state === STATE.LISTENING) talkBtn.classList.add("listening");
    if (state === STATE.PROCESSING) talkBtn.classList.add("processing");
    if (state === STATE.SPEAKING) talkBtn.classList.add("speaking");
}

function updateConnectionStatus(status) {
    connectionStatus.className = "status-badge " + status;
    connectionStatus.textContent =
        status === "connected" ? "Connected" :
        status === "connecting" ? "Connecting..." :
        status === "error" ? "Error" :
        "Disconnected";
}

function addMessage(role, text) {
    const div = document.createElement("div");
    div.className = `message ${role}`;

    const content = document.createElement("div");
    content.textContent = text;
    div.appendChild(content);

    const ts = document.createElement("div");
    ts.className = "timestamp";
    ts.textContent = new Date().toLocaleTimeString();
    div.appendChild(ts);

    messagesDiv.appendChild(div);
    transcript.scrollTop = transcript.scrollHeight;

    // Persist to session storage
    saveTranscript();

    return div;
}

function saveTranscript() {
    const messages = Array.from(messagesDiv.children).map((el) => ({
        role: el.classList.contains("user") ? "user" :
              el.classList.contains("assistant") ? "assistant" : "error",
        text: el.firstChild.textContent,
        time: el.lastChild.textContent,
    }));
    sessionStorage.setItem("jarvis_transcript", JSON.stringify(messages));
}

function loadTranscript() {
    try {
        const saved = sessionStorage.getItem("jarvis_transcript");
        if (!saved) return;
        const messages = JSON.parse(saved);
        for (const msg of messages) {
            const div = document.createElement("div");
            div.className = `message ${msg.role}`;
            const content = document.createElement("div");
            content.textContent = msg.text;
            div.appendChild(content);
            const ts = document.createElement("div");
            ts.className = "timestamp";
            ts.textContent = msg.time;
            div.appendChild(ts);
            messagesDiv.appendChild(div);
        }
        transcript.scrollTop = transcript.scrollHeight;
    } catch (e) {
        // Ignore corrupt session storage
    }
}

// ---- Init ----

loadTranscript();

// Auto-connect: URL hash (one-time share) or remembered access token
const hashToken = window.location.hash.slice(1);
const storedAccessToken = localStorage.getItem(ACCESS_TOKEN_KEY) || "";

function showAuthAfterFailedConnect(err, tokenForRetry) {
    voiceGate.hidden = true;
    pendingDailyCreds = null;
    if (err.status === 401 || err.status === 403) {
        localStorage.removeItem(ACCESS_TOKEN_KEY);
        authTokenInput.value = "";
    } else {
        authTokenInput.value = tokenForRetry;
    }
    authOverlay.hidden = false;
    authError.textContent = err.message || "Connection failed";
    authError.hidden = false;
}

if (hashToken) {
    appToken = hashToken;
    window.location.hash = "";
    authOverlay.hidden = true;
    connectToJarvis({ deferJoin: true }).catch((err) => {
        showAuthAfterFailedConnect(err, hashToken);
    });
} else if (storedAccessToken) {
    appToken = storedAccessToken;
    authOverlay.hidden = true;
    connectToJarvis({ deferJoin: true }).catch((err) => {
        showAuthAfterFailedConnect(err, storedAccessToken);
    });
}
