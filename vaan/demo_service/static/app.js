const form = document.getElementById("submit-form");
const submitBtn = document.getElementById("submit-btn");
const previewBtn = document.getElementById("preview-btn");
const responseBox = document.getElementById("response-box");
const video = document.getElementById("video");

const rtspInput = document.getElementById("rtsp-url");
const hlsInput = document.getElementById("hls-url");

let hlsInstance = null;

function rtspToHls(rtspUrl) {
  try {
    const parsed = new URL(rtspUrl);
    if (!parsed.pathname || parsed.pathname === "/") return hlsInput.value;
    return `http://localhost:8888${parsed.pathname}/index.m3u8`;
  } catch {
    return hlsInput.value;
  }
}

function writeResponse(value) {
  responseBox.textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function loadPreview(url) {
  if (hlsInstance) {
    hlsInstance.destroy();
    hlsInstance = null;
  }

  if (window.Hls && Hls.isSupported()) {
    hlsInstance = new Hls({ maxBufferLength: 12 });
    hlsInstance.loadSource(url);
    hlsInstance.attachMedia(video);
    hlsInstance.on(Hls.Events.ERROR, (_event, data) => {
      writeResponse(`Preview error: ${data.type} / ${data.details}`);
    });
    return;
  }

  video.src = url;
}

rtspInput.addEventListener("blur", () => {
  hlsInput.value = rtspToHls(rtspInput.value.trim());
});

previewBtn.addEventListener("click", () => {
  const url = hlsInput.value.trim();
  if (!url) return;
  loadPreview(url);
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();

  const payload = {
    tenant_id: document.getElementById("tenant-id").value.trim(),
    name: document.getElementById("stream-name").value.trim(),
    rtsp_url: rtspInput.value.trim(),
    trigger_queries: [
      {
        query: document.getElementById("trigger-query").value.trim(),
        threshold: Number(document.getElementById("threshold").value),
        alert_payload_description: "Demo alert",
      },
    ],
    webhook_urls: [],
    chunk_seconds: 10,
    fps: 1,
  };

  const webhookUrl = document.getElementById("webhook-url").value.trim();
  if (webhookUrl) {
    payload.webhook_urls = [webhookUrl];
  } else {
    delete payload.webhook_urls;
  }

  submitBtn.disabled = true;
  submitBtn.textContent = "Submitting...";
  writeResponse("Submitting stream job...");

  try {
    const response = await fetch(`/api/streams/submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const body = await response.json();
    if (!response.ok) {
      writeResponse({ status: response.status, error: body });
      return;
    }

    writeResponse(body);
    hlsInput.value = rtspToHls(payload.rtsp_url);
    loadPreview(hlsInput.value.trim());
  } catch (error) {
    writeResponse(`Request failed: ${error}`);
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "Submit";
  }
});

loadPreview(hlsInput.value.trim());
