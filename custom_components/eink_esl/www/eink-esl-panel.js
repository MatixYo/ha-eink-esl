/**
 * Sidebar panel for E-Ink ESL — styled like the standalone e-ink web tool.
 * Preview quantize is Python-only (POST /api/eink_esl/preview). Frontend only fits.
 */
const PREVIEW_TIMEOUT_MS = 20000;
/** Remember last selected label in the browser only (image lives in HA Store). */
const LAST_DEVICE_KEY = "eink_esl_last_device_v1";
const PANELS = [
  { id: "bwr-154", label: '1.54" BWR', width: 200, height: 200 },
  { id: "bwry-154", label: '1.54" BWRY', width: 200, height: 200 },
  { id: "bwr-213", label: '2.13" BWR', width: 250, height: 122 },
  { id: "bw-213", label: '2.13" BW', width: 250, height: 122 },
  { id: "bwry-213", label: '2.13" BWRY', width: 250, height: 122 },
  { id: "bwr-266", label: '2.66" BWR', width: 296, height: 152 },
  { id: "bwry-266", label: '2.66" BWRY', width: 296, height: 152 },
  { id: "bwr-290", label: '2.90" BWR', width: 296, height: 128 },
  { id: "bwry-290", label: '2.90" BWRY', width: 296, height: 128 },
  { id: "bwr-350", label: '3.50" BWR', width: 384, height: 184 },
  { id: "bwry-350", label: '3.50" BWRY', width: 384, height: 184 },
  { id: "bwr-420", label: '4.20" BWR', width: 400, height: 300 },
  { id: "bwry-420", label: '4.20" BWRY', width: 400, height: 300 },
  { id: "bwr-750", label: '7.50" BWR', width: 800, height: 480 },
  { id: "bwry-750", label: '7.50" BWRY', width: 800, height: 480 },
];

const PANEL_BY_LABEL = Object.fromEntries(PANELS.map((p) => [p.label, p]));
const PROGRESS_EVENT = "eink_esl_transfer_progress";

class EinkEslPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._deviceId = null;
    this._source = null;
    this._dataUrl = null;
    this._objectUrl = null;
    this._busy = false;
    this._sendGeneration = 0;
    this._previewing = false;
    this._fit = "contain";
    this._mode = "floyd-steinberg";
    this._background = "white";
    this._unsubProgress = null;
    this._previewTimer = null;
    this._previewSeq = 0;
    this._previewAbort = null;
    this._deviceListKeyCache = "";
    this._shownPreviewKey = "";
    this._inflightPreviewKey = "";
    this._weatherEntityId = null;
    this._weatherListKeyCache = "";
    this._sendingWeather = false;
    this._displayMode = "image";
    this._weatherHours = [];
    this._rotate180 = false;
    this._hoursTimer = null;
    this._savingDisplay = false;
    this._fileLabel = "";
    this._restoringSlot = false;
    this._restoredForDevice = null;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._renderShell();
      this._bind();
      void this._subscribeProgress();
    }
    this._refreshDevices();
    this._refreshWeatherEntities();
  }

  disconnectedCallback() {
    window.clearTimeout(this._previewTimer);
    this._previewTimer = null;
    window.clearTimeout(this._hoursTimer);
    this._hoursTimer = null;
    if (this._previewAbort) {
      this._previewAbort.abort();
      this._previewAbort = null;
    }
    this._previewSeq += 1;
    this._inflightPreviewKey = "";
    if (typeof this._unsubProgress === "function") {
      this._unsubProgress();
      this._unsubProgress = null;
    }
  }

  connectedCallback() {
    if (this._hass && !this.shadowRoot.querySelector(".wrap")) {
      this._renderShell();
      this._bind();
      void this._subscribeProgress();
      this._refreshDevices();
      this._refreshWeatherEntities();
    }
  }

  _renderShell() {
    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          height: 100%;
          overflow: auto;
          color: var(--primary-text-color);
          background: var(--primary-background-color);
          font-family: var(--paper-font-body1_-_font-family, system-ui, sans-serif);
        }
        * { box-sizing: border-box; }
        .wrap {
          width: min(1040px, calc(100% - 32px));
          margin: 0 auto;
          padding: 28px 0 48px;
        }
        header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 16px;
          gap: 12px;
        }
        h1 { margin: 0; font-size: 1.4rem; font-weight: 600; }
        h2 { margin: 0; font-size: 1rem; font-weight: 600; }
        .device-name { color: var(--secondary-text-color); font-size: 0.9rem; }
        .device-name strong { color: var(--primary-text-color); font-weight: 600; }
        .layout {
          display: grid;
          grid-template-columns: minmax(0, 280px) minmax(0, 1fr);
          gap: 16px;
          align-items: start;
        }
        @media (max-width: 860px) {
          .layout { grid-template-columns: 1fr; }
        }
        .card {
          background: var(--card-background-color);
          border: 1px solid var(--divider-color);
          border-radius: 8px;
          padding: 14px;
          min-width: 0;
        }
        label {
          display: grid;
          gap: 4px;
          margin-top: 12px;
          font-size: 0.75rem;
          color: var(--secondary-text-color);
        }
        label:first-child { margin-top: 0; }
        .field-hint {
          margin: 2px 0 0;
          font-size: 0.75rem;
          color: var(--secondary-text-color);
        }
        label.check {
          display: flex;
          align-items: center;
          gap: 8px;
          margin-top: 10px;
          font-size: 0.85rem;
          color: var(--primary-text-color);
        }
        label.check input {
          width: auto;
          margin: 0;
        }
        select {
          width: 100%;
          border: 1px solid var(--divider-color);
          background: var(--card-background-color);
          color: var(--primary-text-color);
          border-radius: 4px;
          padding: 7px 28px 7px 8px;
          font: inherit;
        }
        .row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
        button {
          border: 1px solid var(--primary-text-color);
          background: var(--card-background-color);
          color: var(--primary-text-color);
          border-radius: 4px;
          padding: 7px 10px;
          font: inherit;
          cursor: pointer;
        }
        button.primary {
          background: var(--primary-color);
          color: var(--text-primary-color, #fff);
          border-color: transparent;
        }
        button:disabled { cursor: not-allowed; opacity: 0.4; }
        select:disabled { opacity: 0.5; cursor: not-allowed; }
        .drop.is-disabled { opacity: 0.5; pointer-events: none; }
        .placeholder.is-busy::after {
          content: "";
          width: 14px;
          height: 14px;
          margin-left: 8px;
          border: 2px solid var(--divider-color);
          border-top-color: var(--primary-color);
          border-radius: 50%;
          animation: spin 0.7s linear infinite;
          flex-shrink: 0;
        }
        @keyframes spin { to { transform: rotate(360deg); } }
        .drop {
          position: relative;
          margin-top: 16px;
          padding: 16px 10px;
          text-align: center;
          border: 1px dashed var(--divider-color);
          border-radius: 4px;
          overflow: hidden;
          min-width: 0;
        }
        .drop strong { display: block; }
        #file-label {
          display: block;
          margin-top: 4px;
          color: var(--secondary-text-color);
          font-size: 0.8rem;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
          max-width: 100%;
        }
        #file-label:empty { display: none; }
        .drop input {
          position: absolute;
          inset: 0;
          opacity: 0;
          cursor: pointer;
        }
        .stage-head {
          display: flex;
          align-items: center;
          justify-content: space-between;
        }
        .swatches { display: flex; gap: 6px; }
        .swatches i {
          width: 12px;
          height: 12px;
          border: 1px solid var(--divider-color);
          display: block;
        }
        .frame {
          margin-top: 8px;
          display: flex;
          justify-content: center;
          align-items: flex-start;
          min-height: 220px;
          max-height: min(85vh, 920px);
          overflow: auto;
          max-width: 100%;
          background: var(--secondary-background-color, transparent);
          border-radius: 4px;
          padding: 12px;
        }
        .placeholder {
          margin: 0;
          display: flex;
          align-items: center;
          justify-content: center;
          text-align: center;
          color: var(--secondary-text-color);
          background: #fff;
          border: 1px solid var(--divider-color);
          flex-shrink: 0;
        }
        canvas {
          display: block;
          /* Do not set max-width:100% — that fractional-shrinks below integer scale. */
          width: auto;
          height: auto;
          image-rendering: pixelated;
          image-rendering: crisp-edges;
          background: #fff;
          border: 1px solid var(--divider-color);
          flex-shrink: 0;
        }
        /* display:block on canvas/placeholder would override the hidden attribute */
        canvas[hidden],
        .placeholder[hidden] {
          display: none !important;
        }
        .meta, .status { margin: 10px 0 0; min-height: 1.2em; }
        .meta { color: var(--secondary-text-color); font-size: 0.85rem; }
        .progress {
          margin-top: 10px;
          height: 4px;
          background: var(--divider-color);
          overflow: hidden;
        }
        .progress[hidden] { display: none; }
        .progress > div {
          height: 100%;
          width: 0;
          background: var(--primary-color);
          transition: width 0.15s ease-out;
        }
        .empty {
          padding: 24px;
          text-align: center;
          color: var(--secondary-text-color);
        }
        .mode-tabs {
          display: flex;
          margin-top: 14px;
          border-bottom: 1px solid var(--divider-color);
          gap: 0;
        }
        .mode-tabs button {
          flex: 1;
          margin: 0;
          border: none;
          border-bottom: 2px solid transparent;
          border-radius: 0;
          background: transparent;
          color: var(--secondary-text-color);
          padding: 10px 8px 8px;
          font: inherit;
          font-weight: 600;
          cursor: pointer;
        }
        .mode-tabs button:hover:not(:disabled):not(.is-active) {
          color: var(--primary-text-color);
          background: var(--secondary-background-color, rgba(0, 0, 0, 0.04));
        }
        .mode-tabs button.is-active {
          color: var(--primary-color);
          border-bottom-color: var(--primary-color);
          background: transparent;
        }
        .mode-tabs button:disabled {
          opacity: 0.45;
          cursor: not-allowed;
        }
        .zone {
          padding-top: 4px;
        }
        .zone[hidden] { display: none !important; }
        input[type="text"] {
          width: 100%;
          border: 1px solid var(--divider-color);
          background: var(--card-background-color);
          color: var(--primary-text-color);
          border-radius: 4px;
          padding: 7px 8px;
          font: inherit;
        }
      </style>
      <div class="wrap">
        <header>
          <h1>E-ink</h1>
          <div class="device-name"><strong id="device-title">No label</strong></div>
        </header>
        <div class="empty" id="empty" hidden>
          No e-ink labels configured. Add one under Settings → Devices &amp; services → E-Ink ESL.
        </div>
        <div class="layout" id="layout">
          <section class="card">
            <label>
              Label
              <select id="device"></select>
            </label>
            <p class="field-hint" id="panel-size"></p>
            <label class="check">
              <input id="rotate-180" type="checkbox" />
              Rotate 180°
            </label>
            <div class="mode-tabs" role="tablist" aria-label="Display mode">
              <button
                type="button"
                role="tab"
                id="mode-image"
                class="is-active"
                aria-selected="true"
                aria-controls="zone-image"
              >Image</button>
              <button
                type="button"
                role="tab"
                id="mode-weather"
                aria-selected="false"
                aria-controls="zone-weather"
              >Weather</button>
            </div>
            <div class="zone" id="zone-image" role="tabpanel" aria-labelledby="mode-image">
              <div class="drop">
                <input id="file" type="file" accept="image/*" />
                <strong>Drop image</strong>
                <span id="file-label"></span>
              </div>
              <label>
                Fit
                <select id="fit">
                  <option value="contain">Fit</option>
                  <option value="cover">Fill</option>
                  <option value="stretch">Stretch</option>
                </select>
              </label>
              <label>
                Background
                <select id="background">
                  <option value="white">White</option>
                  <option value="black">Black</option>
                </select>
              </label>
              <label>
                Color
                <select id="mode">
                  <option value="nearest">Nearest</option>
                  <option value="floyd-steinberg" selected>Dither</option>
                </select>
              </label>
              <div class="row">
                <button type="button" id="clear-image">Clear</button>
              </div>
            </div>
            <div class="zone" id="zone-weather" role="tabpanel" aria-labelledby="mode-weather" hidden>
              <label>
                Weather entity
                <select id="weather"></select>
              </label>
              <label>
                Auto refresh hours
                <input
                  id="weather-hours"
                  type="text"
                  placeholder="e.g. 6, 12"
                  autocomplete="off"
                />
              </label>
              <p class="field-hint">
                Local clock hours (0–23). Empty = manual only. Press Save schedule to store.
              </p>
              <div class="row">
                <button type="button" id="save-weather" disabled>Save schedule</button>
                <button type="button" class="primary" id="send-weather" disabled>
                  Update now
                </button>
              </div>
            </div>
          </section>
          <section class="card">
            <div class="stage-head">
              <h2>Preview</h2>
              <div class="swatches" aria-hidden="true">
                <i style="background:#111"></i>
                <i style="background:#fff"></i>
                <i style="background:#e10600"></i>
                <i style="background:#ffe600"></i>
              </div>
            </div>
            <div class="frame">
              <p class="placeholder" id="placeholder">No image</p>
              <canvas id="preview" hidden></canvas>
            </div>
            <p class="meta" id="meta"></p>
            <div class="progress" id="progress" hidden><div id="progress-bar"></div></div>
            <p class="status" id="status" role="status"></p>
            <div class="row" id="image-send-row">
              <button type="button" class="primary" id="send" disabled>Send</button>
            </div>
          </section>
        </div>
      </div>
    `;
  }

  _bind() {
    const root = this.shadowRoot;
    root.getElementById("device").addEventListener("change", (event) => {
      void this._switchDevice(event.target.value || null);
    });
    root.getElementById("fit").addEventListener("change", (event) => {
      this._fit = event.target.value;
      this._schedulePreview();
    });
    root.getElementById("mode").addEventListener("change", (event) => {
      this._mode = event.target.value;
      this._schedulePreview();
    });
    root.getElementById("background").addEventListener("change", (event) => {
      this._background = event.target.value;
      this._schedulePreview();
    });
    root.getElementById("file").addEventListener("change", (event) => {
      const file = event.target.files?.[0];
      if (file) this._loadFile(file);
    });
    root.getElementById("clear-image").addEventListener("click", () => {
      this._clearSource();
      this._schedulePreview();
      this._setStatus("Cleared.");
      this._updateActions();
    });
    root.getElementById("mode-image").addEventListener("click", () => {
      void this._setDisplayMode("image");
    });
    root.getElementById("mode-weather").addEventListener("click", () => {
      void this._setDisplayMode("weather");
    });
    root.getElementById("weather").addEventListener("change", (event) => {
      this._weatherEntityId = event.target.value || null;
      this._updateActions();
    });
    root.getElementById("weather-hours").addEventListener("input", (event) => {
      this._weatherHours = this._parseHoursInput(event.target.value);
      this._updateActions();
    });
    root.getElementById("rotate-180").addEventListener("change", (event) => {
      void this._setRotate180(Boolean(event.target.checked));
    });
    root
      .getElementById("save-weather")
      .addEventListener("click", () => void this._saveWeatherSchedule());
    root
      .getElementById("send-weather")
      .addEventListener("click", () => void this._sendWeather());
    root.getElementById("send").addEventListener("click", () => void this._send());
  }

  async _saveWeatherSchedule() {
    if (!this._deviceId || !this._weatherEntityId) {
      this._setStatus("Choose a weather entity first.");
      return;
    }
    const hoursInput = this.shadowRoot.getElementById("weather-hours");
    this._weatherHours = this._parseHoursInput(hoursInput?.value || "");
    const ok = await this._saveDisplayOptions({
      display_mode: "weather",
      weather_entity_id: this._weatherEntityId,
      weather_hours: this._weatherHours,
    });
    if (ok) {
      const hoursText = this._weatherHours.length
        ? this._formatHoursInput(this._weatherHours)
        : "manual only";
      this._setStatus(`Schedule saved (${hoursText}).`);
    }
  }

  _parseHoursInput(raw) {
    if (!raw || !String(raw).trim()) return [];
    const hours = new Set();
    for (const part of String(raw).replace(/;/g, ",").split(",")) {
      const trimmed = part.trim();
      if (!trimmed) continue;
      const hour = Number.parseInt(trimmed, 10);
      if (Number.isInteger(hour) && hour >= 0 && hour <= 23) hours.add(hour);
    }
    return [...hours].sort((a, b) => a - b);
  }

  _formatHoursInput(hours) {
    return (hours || []).join(", ");
  }

  _applyDisplayModeUi() {
    const root = this.shadowRoot;
    if (!root) return;
    const isWeather = this._displayMode === "weather";
    root.getElementById("zone-image")?.toggleAttribute("hidden", isWeather);
    root.getElementById("zone-weather")?.toggleAttribute("hidden", !isWeather);
    root.getElementById("image-send-row")?.toggleAttribute("hidden", isWeather);
    const tabImage = root.getElementById("mode-image");
    const tabWeather = root.getElementById("mode-weather");
    tabImage?.classList.toggle("is-active", !isWeather);
    tabWeather?.classList.toggle("is-active", isWeather);
    tabImage?.setAttribute("aria-selected", String(!isWeather));
    tabWeather?.setAttribute("aria-selected", String(isWeather));
    const hoursInput = root.getElementById("weather-hours");
    if (hoursInput && document.activeElement !== hoursInput) {
      hoursInput.value = this._formatHoursInput(this._weatherHours);
    }
    const rotate = root.getElementById("rotate-180");
    if (rotate) rotate.checked = Boolean(this._rotate180);
    this._updateActions();
  }

  async _setRotate180(enabled) {
    const previous = this._rotate180;
    this._rotate180 = enabled;
    this._applyDisplayModeUi();
    const ok = await this._saveDisplayOptions({ rotate_180: enabled });
    if (!ok) {
      this._rotate180 = previous;
      this._applyDisplayModeUi();
      return;
    }
    this._schedulePreview();
  }

  async _loadDisplayOptions(deviceId) {
    if (!this._hass || !deviceId) return;
    try {
      const response = await this._hass.fetchWithAuth(
        `/api/eink_esl/display?device_id=${encodeURIComponent(deviceId)}`
      );
      if (!response.ok) return;
      const data = await response.json();
      this._displayMode =
        data.display_mode === "weather" ? "weather" : "image";
      if (data.weather_entity_id) {
        this._weatherEntityId = data.weather_entity_id;
      }
      this._weatherHours = Array.isArray(data.weather_hours)
        ? data.weather_hours.map((h) => Number(h)).filter((h) => h >= 0 && h <= 23)
        : [];
      this._rotate180 = Boolean(data.rotate_180);
      this._applyDisplayModeUi();
      this._refreshWeatherEntities();
    } catch {
      /* keep previous UI */
    }
  }

  async _saveDisplayOptions(patch) {
    if (!this._hass || !this._deviceId || this._savingDisplay) return false;
    this._savingDisplay = true;
    try {
      const body = {
        device_id: this._deviceId,
        ...patch,
      };
      const response = await this._hass.fetchWithAuth("/api/eink_esl/display", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        let detail = `Options HTTP ${response.status}`;
        try {
          const errBody = await response.json();
          if (errBody?.message) detail = errBody.message;
        } catch {
          /* ignore */
        }
        this._setStatus(detail);
        return false;
      }
      const data = await response.json();
      this._displayMode =
        data.display_mode === "weather" ? "weather" : "image";
      this._weatherEntityId = data.weather_entity_id || this._weatherEntityId;
      this._weatherHours = Array.isArray(data.weather_hours)
        ? data.weather_hours
        : this._weatherHours;
      if (typeof data.rotate_180 === "boolean") {
        this._rotate180 = data.rotate_180;
      }
      this._applyDisplayModeUi();
      return true;
    } catch (error) {
      this._setStatus(error?.message || String(error));
      return false;
    } finally {
      this._savingDisplay = false;
      this._updateActions();
    }
  }

  async _setDisplayMode(mode) {
    if (mode === this._displayMode) {
      this._applyDisplayModeUi();
      return;
    }
    if (mode === "weather") {
      this._refreshWeatherEntities();
      if (!this._weatherEntityId) {
        const list = this._weatherEntities();
        this._weatherEntityId = list[0] || null;
        const select = this.shadowRoot.getElementById("weather");
        if (select && this._weatherEntityId) select.value = this._weatherEntityId;
      }
      if (!this._weatherEntityId) {
        this._displayMode = "weather";
        this._applyDisplayModeUi();
        this._setStatus("No weather entities in Home Assistant.");
        return;
      }
      const ok = await this._saveDisplayOptions({
        display_mode: "weather",
        weather_entity_id: this._weatherEntityId,
        weather_hours: this._weatherHours,
      });
      if (ok) this._setStatus("Weather mode — Save schedule or Update now.");
      return;
    }
    const ok = await this._saveDisplayOptions({ display_mode: "image" });
    if (ok) this._setStatus("Image mode.");
  }

  /**
   * Remember the last frame for this label in Home Assistant Store
   * (``.storage/eink_esl.slots``), not the browser.
   */
  async _persistCurrentSlot({ image = true } = {}) {
    if (!this._hass || !this._deviceId) return;
    try {
      window.localStorage.setItem(LAST_DEVICE_KEY, this._deviceId);
    } catch {
      /* ignore */
    }
    const body = {
      device_id: this._deviceId,
      weather_entity_id: this._weatherEntityId || null,
      display_mode: this._displayMode,
      weather_hours: this._weatherHours,
      label: this._fileLabel || "",
    };
    if (image && this._source) {
      const size = this._panelSize();
      const fitted = this._fittedPreviewDataUrl(size);
      if (!fitted) return;
      body.image = fitted;
      body.fit = "stretch";
      body.mode = this._mode;
      body.background = this._background;
      body.width = size.width;
      body.height = size.height;
      body.label = this._fileLabel || body.label;
    }
    try {
      const response = await this._hass.fetchWithAuth("/api/eink_esl/slot", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        /* keep UI usable if Store write fails */
      }
    } catch {
      /* offline / reload — preview still works */
    }
  }

  _clearSource() {
    if (this._objectUrl) {
      URL.revokeObjectURL(this._objectUrl);
      this._objectUrl = null;
    }
    this._source = null;
    this._dataUrl = null;
    this._fileLabel = "";
    this._shownPreviewKey = "";
    this._inflightPreviewKey = "";
    const label = this.shadowRoot?.getElementById("file-label");
    if (label) {
      label.textContent = "";
      label.title = "";
    }
    const fileInput = this.shadowRoot?.getElementById("file");
    if (fileInput) fileInput.value = "";
  }

  async _switchDevice(nextId) {
    if (nextId === this._deviceId) return;
    await this._persistCurrentSlot();
    this._clearSource();
    this._deviceId = nextId;
    this._restoredForDevice = nextId;
    this._updateActions();
    this._updateDeviceTitle();
    this._updatePanelSizeHint();
    await this._loadDisplayOptions(nextId);
    await this._restoreSlotForDevice(nextId);
    this._updateActions();
  }

  async _restoreSlotForDevice(deviceId) {
    if (!deviceId || this._restoringSlot || !this._hass) return;
    this._restoringSlot = true;
    try {
      const response = await this._hass.fetchWithAuth(
        `/api/eink_esl/slot?device_id=${encodeURIComponent(deviceId)}`
      );
      if (!response.ok) {
        this._schedulePreview();
        return;
      }
      const slot = await response.json();
      // Config-entry options (loaded earlier) own mode/hours; slot fills entity if needed.
      const weatherId = slot.weather_entity_id;
      if (weatherId && !this._weatherEntityId) {
        this._weatherEntityId = weatherId;
      }
      if (this._weatherEntityId) {
        const weatherSelect = this.shadowRoot.getElementById("weather");
        if (
          weatherSelect &&
          [...weatherSelect.options].some(
            (o) => o.value === this._weatherEntityId
          )
        ) {
          weatherSelect.value = this._weatherEntityId;
        }
      }
      this._applyDisplayModeUi();
      if (slot.empty || !slot.content) {
        this._schedulePreview();
        return;
      }

      const dataUrl = `data:${slot.content_type || "image/png"};base64,${slot.content}`;
      this._fit = slot.fit || "stretch";
      this._mode = slot.mode || "nearest";
      this._background = slot.background || "white";
      const root = this.shadowRoot;
      const fit = root.getElementById("fit");
      const mode = root.getElementById("mode");
      const background = root.getElementById("background");
      if (fit) fit.value = this._fit;
      if (mode) mode.value = this._mode;
      if (background) background.value = this._background;

      await new Promise((resolve, reject) => {
        const image = new Image();
        image.onload = () => {
          this._source = image;
          this._dataUrl = dataUrl;
          const name = slot.label || "Last frame";
          const width = slot.width || image.naturalWidth;
          const height = slot.height || image.naturalHeight;
          this._fileLabel = name;
          const fileLabel = root.getElementById("file-label");
          if (fileLabel) {
            fileLabel.textContent = this._formatFileLabel(name, width, height);
            fileLabel.title = `${name} · ${width}×${height}`;
          }
          resolve();
        };
        image.onerror = () => reject(new Error("Cached image unreadable"));
        image.src = dataUrl;
      });
      this._schedulePreview();
    } catch {
      this._clearSource();
      this._schedulePreview();
    } finally {
      this._restoringSlot = false;
    }
  }

  async _subscribeProgress() {
    if (!this._hass || this._unsubProgress) return;
    this._unsubProgress = await this._hass.connection.subscribeEvents(
      (event) => this._onProgressEvent(event),
      PROGRESS_EVENT
    );
  }

  _selectedAddress() {
    const device = this._eslDevices().find((item) => item.id === this._deviceId);
    if (!device) return null;
    const connection = (device.connections || []).find(
      (pair) => pair[0] === "bluetooth"
    );
    return connection ? String(connection[1]).toUpperCase() : null;
  }

  _onProgressEvent(event) {
    if (!this._busy) return;
    const data = event.data || {};
    const address = this._selectedAddress();
    if (address && data.address && data.address.toUpperCase() !== address) {
      return;
    }
    if (data.message) this._setStatus(data.message);
    const progress = this.shadowRoot.getElementById("progress");
    const bar = this.shadowRoot.getElementById("progress-bar");
    if (!progress || !bar) return;

    if (data.phase === "chunks" && data.total > 0) {
      progress.hidden = false;
      bar.style.width = `${Math.min(100, (100 * data.sent) / data.total)}%`;
    } else if (
      data.phase === "waiting" ||
      data.phase === "encoding" ||
      data.phase === "probing" ||
      data.phase === "connecting"
    ) {
      progress.hidden = false;
      bar.style.width = "15%";
    } else if (data.phase === "done") {
      progress.hidden = false;
      bar.style.width = "100%";
    } else if (data.phase === "display" || data.phase === "clear") {
      progress.hidden = false;
      bar.style.width = data.phase === "display" ? "95%" : "40%";
    }
  }

  _showProgressBusy() {
    const progress = this.shadowRoot.getElementById("progress");
    const bar = this.shadowRoot.getElementById("progress-bar");
    if (progress && bar) {
      progress.hidden = false;
      bar.style.width = "8%";
    }
  }

  _hideProgress() {
    const progress = this.shadowRoot.getElementById("progress");
    const bar = this.shadowRoot.getElementById("progress-bar");
    if (progress && bar) {
      progress.hidden = true;
      bar.style.width = "0%";
    }
  }

  _eslDevices() {
    const devices = this._hass?.devices || {};
    return Object.values(devices).filter((device) =>
      (device.identifiers || []).some((pair) => pair[0] === "eink_esl")
    );
  }

  _updateDeviceTitle() {
    const title = this.shadowRoot.getElementById("device-title");
    const device = this._eslDevices().find((item) => item.id === this._deviceId);
    title.textContent = device
      ? device.name_by_user || device.name || device.id
      : "No label";
  }

  _deviceListKey(list) {
    return list
      .map(
        (device) =>
          `${device.id}\0${device.name_by_user || ""}\0${device.name || ""}\0${
            device.model || ""
          }`
      )
      .join("\n");
  }

  _refreshDevices() {
    const select = this.shadowRoot.getElementById("device");
    const empty = this.shadowRoot.getElementById("empty");
    const layout = this.shadowRoot.getElementById("layout");
    if (!select) return;

    const list = this._eslDevices().sort((a, b) =>
      (a.name_by_user || a.name || "").localeCompare(b.name_by_user || b.name || "")
    );
    const listKey = this._deviceListKey(list);
    const previousDeviceId = this._deviceId;
    const previousPanelKey = this._panelPreviewKey();

    // hass updates on every HA state change — only rebuild when ESL devices change.
    if (listKey !== this._deviceListKeyCache) {
      this._deviceListKeyCache = listKey;
      empty.hidden = list.length > 0;
      layout.hidden = list.length === 0;

      select.innerHTML = "";
      for (const device of list) {
        const option = document.createElement("option");
        option.value = device.id;
        const model = device.model ? ` · ${device.model}` : "";
        option.textContent = `${device.name_by_user || device.name || device.id}${model}`;
        select.append(option);
      }
    }

    let deviceChanged = false;
    if (list.length) {
      const remembered = window.localStorage.getItem(LAST_DEVICE_KEY);
      const still = list.some((device) => device.id === previousDeviceId);
      const rememberedOk =
        remembered && list.some((device) => device.id === remembered);
      const nextId = still
        ? previousDeviceId
        : rememberedOk
          ? remembered
          : list[0].id;
      deviceChanged = nextId !== previousDeviceId;
      this._deviceId = nextId;
      select.value = this._deviceId;
    } else {
      deviceChanged = previousDeviceId != null;
      this._deviceId = null;
    }
    this._updateDeviceTitle();
    this._updatePanelSizeHint();
    this._updateActions();

    // First paint or label switch: restore options + cached frame.
    if (
      this._deviceId &&
      (deviceChanged || this._restoredForDevice !== this._deviceId)
    ) {
      this._restoredForDevice = this._deviceId;
      void (async () => {
        await this._loadDisplayOptions(this._deviceId);
        await this._restoreSlotForDevice(this._deviceId);
      })();
      return;
    }

    // Re-preview only when the selected label / panel geometry changed.
    if (this._panelPreviewKey() !== previousPanelKey) {
      this._schedulePreview();
    }
  }

  _updatePanelSizeHint() {
    const hint = this.shadowRoot.getElementById("panel-size");
    if (!hint) return;
    if (!this._deviceId) {
      hint.textContent = "";
      return;
    }
    const size = this._panelSize();
    hint.textContent = `${size.width} × ${size.height} px · ${size.label}`;
  }

  _weatherEntities() {
    const states = this._hass?.states || {};
    return Object.keys(states)
      .filter((entityId) => entityId.startsWith("weather."))
      .sort((a, b) => {
        const nameA = states[a]?.attributes?.friendly_name || a;
        const nameB = states[b]?.attributes?.friendly_name || b;
        return String(nameA).localeCompare(String(nameB));
      });
  }

  _refreshWeatherEntities() {
    const select = this.shadowRoot.getElementById("weather");
    if (!select || !this._hass) return;

    const list = this._weatherEntities();
    const listKey = list.join("\n");
    const previous = this._weatherEntityId;

    if (listKey !== this._weatherListKeyCache) {
      this._weatherListKeyCache = listKey;
      select.innerHTML = "";
      if (!list.length) {
        const option = document.createElement("option");
        option.value = "";
        option.textContent = "No weather entities";
        select.append(option);
      } else {
        for (const entityId of list) {
          const option = document.createElement("option");
          option.value = entityId;
          const state = this._hass.states[entityId];
          const name = state?.attributes?.friendly_name || entityId;
          option.textContent = name;
          select.append(option);
        }
      }
    }

    if (list.length) {
      const still = list.includes(previous);
      this._weatherEntityId = still ? previous : list[0];
      select.value = this._weatherEntityId;
    } else {
      this._weatherEntityId = null;
      select.value = "";
    }
    this._updateActions();
  }

  _panelPreviewKey() {
    const size = this._panelSize();
    return `${this._deviceId || ""}|${size.width}x${size.height}`;
  }

  /** Identity of what Python would quantize — skip repeat POSTs for the same inputs. */
  _previewRequestKey() {
    const size = this._panelSize();
    return [
      this._deviceId || "",
      this._dataUrl || "",
      size.width,
      size.height,
      this._fit,
      this._mode,
      this._background,
    ].join("|");
  }

  _panelSize() {
    const device = this._eslDevices().find((item) => item.id === this._deviceId);
    const fromModel = device?.model && PANEL_BY_LABEL[device.model];
    if (fromModel) return fromModel;
    return PANEL_BY_LABEL['3.50" BWRY'] || PANELS[10];
  }

  _formatFileLabel(name, width, height) {
    const meta = `${width}×${height}`;
    if (name.length <= 36) return `${name} · ${meta}`;
    return `${name.slice(0, 16)}…${name.slice(-12)} · ${meta}`;
  }

  _loadFile(file) {
    if (!file.type.startsWith("image/")) {
      this._setStatus("Not an image.");
      return;
    }
    if (this._objectUrl) URL.revokeObjectURL(this._objectUrl);
    this._objectUrl = URL.createObjectURL(file);
    const reader = new FileReader();
    reader.onload = () => {
      this._dataUrl = String(reader.result);
      const image = new Image();
      image.onload = () => {
        this._source = image;
        this._fileLabel = file.name;
        const label = this.shadowRoot.getElementById("file-label");
        label.textContent = this._formatFileLabel(
          file.name,
          image.naturalWidth,
          image.naturalHeight
        );
        label.title = `${file.name} · ${image.naturalWidth}×${image.naturalHeight}`;
        this._schedulePreview();
        this._updateActions();
      };
      image.onerror = () => this._setStatus("Couldn't read the file.");
      image.src = this._objectUrl;
    };
    reader.onerror = () => this._setStatus("Couldn't read the file.");
    reader.readAsDataURL(file);
  }

  async _sendWeather() {
    if (
      !this._hass ||
      !this._deviceId ||
      !this._weatherEntityId ||
      this._busy ||
      this._sendingWeather
    ) {
      return;
    }
    this._sendingWeather = true;
    this._sendGeneration += 1;
    const generation = this._sendGeneration;
    this._setBusy(true);
    this._showProgressBusy();
    this._setStatus("Updating weather…");
    try {
      // Render + BLE push (same path as the hourly schedule).
      await this._hass.callService("eink_esl", "upload_weather", {
        device_id: this._deviceId,
        entity_id: this._weatherEntityId,
      });
      if (generation !== this._sendGeneration) return;
      this._setStatus("Updated.");
      // Refresh preview from slot after BLE transfer caches the frame.
      await this._restoreSlotForDevice(this._deviceId);
    } catch (error) {
      if (generation !== this._sendGeneration) return;
      const message = error?.message || String(error);
      if (/transfer cancelled/i.test(message)) {
        this._setStatus("Cancelled.");
      } else {
        this._setStatus(message);
      }
    } finally {
      this._sendingWeather = false;
      if (generation === this._sendGeneration) {
        this._setBusy(false);
        window.setTimeout(() => this._hideProgress(), 800);
      }
      this._updateActions();
    }
  }

  /**
   * Treat a server-rendered PNG as the current image (same path as a file drop).
   * Weather frames are already panel-sized with exact pigments → nearest + stretch.
   */
  _adoptGeneratedImage(dataUrl, width, height, label) {
    return new Promise((resolve, reject) => {
      if (this._objectUrl) {
        URL.revokeObjectURL(this._objectUrl);
        this._objectUrl = null;
      }
      this._dataUrl = dataUrl;
      this._fit = "stretch";
      this._mode = "nearest";
      this._background = "white";
      const root = this.shadowRoot;
      const fit = root.getElementById("fit");
      const mode = root.getElementById("mode");
      const background = root.getElementById("background");
      if (fit) fit.value = this._fit;
      if (mode) mode.value = this._mode;
      if (background) background.value = this._background;

      const image = new Image();
      image.onload = () => {
        this._source = image;
        const fileLabel = root.getElementById("file-label");
        const name = label || "Weather";
        this._fileLabel = name;
        fileLabel.textContent = this._formatFileLabel(name, width, height);
        fileLabel.title = `${name} · ${width}×${height}`;
        const fileInput = root.getElementById("file");
        if (fileInput) fileInput.value = "";
        // Weather POST already wrote HA Store; still refresh label metadata.
        void this._persistCurrentSlot({ image: false });
        this._schedulePreview();
        this._updateActions();
        resolve();
      };
      image.onerror = () => reject(new Error("Couldn't load weather image."));
      image.src = dataUrl;
    });
  }

  _schedulePreview() {
    window.clearTimeout(this._previewTimer);
    this._previewTimer = window.setTimeout(() => void this._drawPreview(), 80);
  }

  /**
   * Integer zoom of panel pixels (1:1 device resolution × N).
   * Prefer ≥2× for small ESL panels so weather type stays readable in HA UI.
   */
  _displaySize(width, height) {
    const frame = this.shadowRoot.getElementById("preview")?.parentElement;
    const pad = 24;
    const maxWidth = frame
      ? Math.max(width, frame.clientWidth - pad)
      : Math.max(width * 2, 800);
    const maxHeight = Math.min(
      typeof window !== "undefined" ? window.innerHeight * 0.75 : 800,
      900
    );

    let scale = Math.floor(maxWidth / width);
    while (scale > 1 && height * scale > maxHeight) {
      scale -= 1;
    }
    // Small panels (≤400px wide): at least 2× when the frame allows.
    if (width <= 400 && scale < 2 && width * 2 <= maxWidth && height * 2 <= maxHeight) {
      scale = 2;
    }
    if (scale < 1) scale = 1;

    return {
      cssWidth: width * scale,
      cssHeight: height * scale,
      scale,
    };
  }

  _applyDisplaySize(element, width, height) {
    const { cssWidth, cssHeight, scale } = this._displaySize(width, height);
    element.style.width = `${cssWidth}px`;
    element.style.height = `${cssHeight}px`;
    element.dataset.previewScale = String(scale);
  }

  _showPlaceholder(text, panel, busy = false) {
    const canvas = this.shadowRoot.getElementById("preview");
    const placeholder = this.shadowRoot.getElementById("placeholder");
    canvas.hidden = true;
    canvas.removeAttribute("width");
    canvas.removeAttribute("height");
    canvas.style.width = "";
    canvas.style.height = "";
    placeholder.hidden = false;
    placeholder.textContent = text;
    placeholder.classList.toggle("is-busy", busy);
    this._applyDisplaySize(placeholder, panel.width, panel.height);
  }

  /** Fit to panel pixels (no dither) — PNG for Python preview / upload encode. */
  _fittedPreviewDataUrl(panel) {
    const width = panel.width;
    const height = panel.height;
    const offscreen = document.createElement("canvas");
    offscreen.width = width;
    offscreen.height = height;
    const context = offscreen.getContext("2d");
    if (!context || !this._source) return null;
    context.fillStyle = this._background === "black" ? "#000000" : "#ffffff";
    context.fillRect(0, 0, width, height);
    this._drawFitted(context, this._source, width, height);
    return offscreen.toDataURL("image/png");
  }

  _drawFitted(context, image, width, height) {
    if (this._fit === "stretch") {
      context.imageSmoothingEnabled =
        image.naturalWidth > width || image.naturalHeight > height;
      context.drawImage(image, 0, 0, width, height);
      return;
    }
    const scale =
      this._fit === "contain"
        ? Math.min(width / image.naturalWidth, height / image.naturalHeight)
        : Math.max(width / image.naturalWidth, height / image.naturalHeight);
    const drawnWidth = Math.max(1, Math.round(image.naturalWidth * scale));
    const drawnHeight = Math.max(1, Math.round(image.naturalHeight * scale));
    context.imageSmoothingEnabled = scale < 1;
    context.drawImage(
      image,
      Math.floor((width - drawnWidth) / 2),
      Math.floor((height - drawnHeight) / 2),
      drawnWidth,
      drawnHeight
    );
  }

  async _fetchPreview(fittedDataUrl, signal) {
    const body = {
      device_id: this._deviceId,
      image: fittedDataUrl,
      // Already fitted locally — server only quantizes.
      fit: "stretch",
      mode: this._mode,
      background: this._background,
    };
    // fetchWithAuth so AbortSignal cancels the HTTP request (callApi cannot).
    const response = await this._hass.fetchWithAuth("/api/eink_esl/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
    if (!response.ok) {
      let detail = `Preview HTTP ${response.status}`;
      try {
        const errBody = await response.json();
        if (errBody?.message) detail = errBody.message;
      } catch {
        /* ignore */
      }
      throw new Error(detail);
    }
    return response.json();
  }

  _previewMetaText(size, scale) {
    const zoom =
      scale && scale !== 1 ? ` · preview ${scale}×` : "";
    return `${size.width}×${size.height} · ${size.label} · ${
      this._mode === "nearest" ? "nearest" : "dither"
    }${zoom}`;
  }

  _restoreShownPreview(size) {
    const canvas = this.shadowRoot.getElementById("preview");
    const placeholder = this.shadowRoot.getElementById("placeholder");
    const meta = this.shadowRoot.getElementById("meta");
    if (!canvas || canvas.width <= 0) return false;
    canvas.hidden = false;
    placeholder.hidden = true;
    placeholder.classList.remove("is-busy");
    this._applyDisplaySize(canvas, size.width, size.height);
    const scale = Number(canvas.dataset.previewScale || 1);
    meta.textContent = this._previewMetaText(size, scale);
    this._setPreviewing(false);
    return true;
  }

  async _drawPreview() {
    const canvas = this.shadowRoot.getElementById("preview");
    const placeholder = this.shadowRoot.getElementById("placeholder");
    const meta = this.shadowRoot.getElementById("meta");
    const size = this._panelSize();
    const requestKey = this._previewRequestKey();

    if (!this._source || !this._deviceId || !this._hass) {
      if (this._previewAbort) {
        this._previewAbort.abort();
        this._previewAbort = null;
      }
      this._setPreviewing(false);
      this._shownPreviewKey = "";
      this._inflightPreviewKey = "";
      this._showPlaceholder("No image", size);
      meta.textContent = `${size.width}×${size.height} · ${size.label}`;
      return;
    }

    // Same POST already running — leave it alone.
    if (requestKey === this._inflightPreviewKey) {
      return;
    }

    // User reverted to inputs we already painted — abort any other inflight
    // request and show the existing canvas instead of starting Encoding again.
    if (requestKey === this._shownPreviewKey) {
      if (this._previewAbort) {
        this._previewAbort.abort();
        this._previewAbort = null;
      }
      this._inflightPreviewKey = "";
      this._previewSeq += 1;
      if (this._restoreShownPreview(size)) return;
      this._shownPreviewKey = "";
    }

    if (this._previewAbort) {
      this._previewAbort.abort();
      this._previewAbort = null;
    }

    const seq = ++this._previewSeq;
    this._shownPreviewKey = "";
    this._inflightPreviewKey = requestKey;
    this._setPreviewing(true);
    this._showPlaceholder("Encoding…", size, true);
    meta.textContent = `${size.width}×${size.height} · ${size.label}`;

    const fitted = this._fittedPreviewDataUrl(size);
    if (!fitted) {
      this._inflightPreviewKey = "";
      this._setPreviewing(false);
      this._showPlaceholder("Preview failed", size);
      meta.textContent = "Could not prepare image";
      return;
    }

    const controller = new AbortController();
    this._previewAbort = controller;
    const timer = window.setTimeout(() => controller.abort(), PREVIEW_TIMEOUT_MS);

    try {
      const result = await this._fetchPreview(fitted, controller.signal);
      if (seq !== this._previewSeq) return;

      const width = result.width;
      const height = result.height;
      const image = new Image();
      await new Promise((resolve, reject) => {
        image.onload = resolve;
        image.onerror = () => reject(new Error("Bad preview image"));
        image.src = `data:${result.content_type};base64,${result.content}`;
      });
      if (seq !== this._previewSeq) return;

      canvas.width = width;
      canvas.height = height;
      const context = canvas.getContext("2d");
      if (!context) return;
      context.imageSmoothingEnabled = false;
      context.drawImage(image, 0, 0);
      this._applyDisplaySize(canvas, width, height);
      canvas.hidden = false;
      placeholder.hidden = true;
      placeholder.classList.remove("is-busy");
      this._shownPreviewKey = requestKey;
      const scale = Number(canvas.dataset.previewScale || 1);
      meta.textContent = this._previewMetaText(
        { width, height, label: size.label },
        scale
      );
      // Cache fitted frame in HA Store so any client restores this label's image.
      void this._persistCurrentSlot();
    } catch (error) {
      if (seq !== this._previewSeq) return;
      this._shownPreviewKey = "";
      if (error?.name === "AbortError") {
        this._showPlaceholder("Preview timed out", size);
        meta.textContent = "Try a smaller image, or wait and retry";
      } else {
        this._showPlaceholder("Preview failed", size);
        meta.textContent = error?.message || String(error);
      }
    } finally {
      window.clearTimeout(timer);
      if (this._previewAbort === controller) this._previewAbort = null;
      if (this._inflightPreviewKey === requestKey) this._inflightPreviewKey = "";
      if (seq === this._previewSeq) this._setPreviewing(false);
    }
  }

  _updateActions() {
    const root = this.shadowRoot;
    if (!root) return;
    const isWeather = this._displayMode === "weather";
    const send = root.getElementById("send");
    // Keep Send clickable while busy so a second press aborts the in-flight upload.
    const canSend =
      !isWeather &&
      Boolean(this._deviceId) &&
      Boolean(this._source) &&
      !this._previewing &&
      !this._sendingWeather;
    if (send) {
      send.disabled = !canSend;
      send.textContent = this._busy ? "Abort & send…" : "Send";
    }

    const saveWeather = root.getElementById("save-weather");
    if (saveWeather) {
      saveWeather.disabled =
        this._busy ||
        this._sendingWeather ||
        this._savingDisplay ||
        !this._deviceId ||
        !this._weatherEntityId;
    }

    const sendWeather = root.getElementById("send-weather");
    if (sendWeather) {
      sendWeather.disabled =
        this._busy ||
        this._sendingWeather ||
        !this._deviceId ||
        !this._weatherEntityId;
      sendWeather.textContent = this._sendingWeather
        ? "Updating…"
        : this._busy
          ? "Abort & update…"
          : "Update now";
    }

    const locked = this._busy || this._sendingWeather;
    for (const id of [
      "device",
      "fit",
      "background",
      "mode",
      "file",
      "weather",
      "weather-hours",
      "clear-image",
      "mode-image",
      "mode-weather",
    ]) {
      const el = root.getElementById(id);
      if (el) el.disabled = locked;
    }
    if (saveWeather && locked) saveWeather.disabled = true;
    root.getElementById("file")?.closest(".drop")?.classList.toggle(
      "is-disabled",
      locked
    );
  }

  _setStatus(message) {
    this.shadowRoot.getElementById("status").textContent = message;
  }

  _setBusy(busy) {
    this._busy = busy;
    this._updateActions();
  }

  _setPreviewing(previewing) {
    this._previewing = previewing;
    this._updateActions();
  }

  async _send() {
    if (!this._hass || !this._deviceId || !this._source || this._previewing) {
      return;
    }
    // New Send bumps generation: backend aborts any in-flight upload on this label.
    this._sendGeneration += 1;
    const generation = this._sendGeneration;
    this._setBusy(true);
    this._showProgressBusy();
    this._setStatus(
      generation > 1 ? "Aborting previous transfer…" : "Starting…"
    );
    try {
      // Same panel-sized PNG as preview — avoid shipping multi‑MB originals to HA.
      const fitted = this._fittedPreviewDataUrl(this._panelSize());
      if (!fitted) throw new Error("Could not prepare image for upload.");
      await this._hass.callService("eink_esl", "upload_image", {
        device_id: this._deviceId,
        image: fitted,
        fit: "stretch",
        mode: this._mode,
        background: this._background,
      });
      if (generation !== this._sendGeneration) return;
      // Backend also caches the quantized frame after a successful BLE transfer.
      void this._persistCurrentSlot();
      this._setStatus("Sent.");
    } catch (error) {
      if (generation !== this._sendGeneration) return;
      const message = error?.message || String(error);
      // Superseded upload — ignore quiet cancel from the previous call.
      if (/transfer cancelled/i.test(message)) {
        this._setStatus("Cancelled.");
      } else {
        this._setStatus(message);
      }
    } finally {
      if (generation === this._sendGeneration) {
        this._setBusy(false);
        window.setTimeout(() => this._hideProgress(), 800);
      }
    }
  }
}

if (!customElements.get("eink-esl-panel")) {
  customElements.define("eink-esl-panel", EinkEslPanel);
}
