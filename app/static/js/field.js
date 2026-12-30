(function () {
  "use strict";

  var DB_NAME = "calibai-field-v1";
  var DB_VERSION = 1;
  var LAST_PROJECT_KEY = "calibai-field-last-project-id";
  var SESSION_PROJECT_KEY = "calibai-field-project-id";
  var PENDING_KEY = "calibai-field-has-pending";
  var AUDIO_TYPES = [
    "audio/mp4",
    "audio/mp4;codecs=mp4a.40.2",
    "audio/aac",
    "audio/webm;codecs=opus",
  ];

  var dbPromise = null;
  var recorder = null;
  var recordedBlob = null;
  var recordingPending = false;
  var savingCapture = false;
  var recordedMime = "";
  var photos = [];
  var persistenceReady = false;
  var syncing = false;
  var FIELD_COPY = {
    signOut: "Sign out",
    saved: "Saved",
    saving: "Syncing…",
    savedOnPhone: "Saved on this phone — will sync when connected",
    needsRetry: "Sync needs attention — your work is still on this phone",
    eventSaveFailed: "This observation could not be saved.",
    originalSaveFailed: "The original photo or file could not be saved.",
    captureStartFailed: "This phone could not start a capture. Try again.",
    addBeforeSave: "Add a photo, recording, or note before saving.",
    logoutConfirm: "Work on this phone has not reached the office. Signing out removes it from this phone. Sign out?",
    otherProjectPending:
      "A capture is still waiting on another project. Open that project to send it, or discard it?",
    discardOtherPending: "Discard the waiting capture for the other project?",
    retryOne: "1 pending on this phone.",
    retryManySuffix: " pending on this phone.",
  };

  function csrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function setStatus(text) {
    var live = document.getElementById("field-live-status");
    if (live) live.textContent = text || "";
  }

  function setFeedback(text, state) {
    var node = document.getElementById("field-feedback");
    if (!node) return;
    node.textContent = text || "";
    if (state) node.setAttribute("data-state", state);
  }

  function visibleError(err, fallback) {
    return fallback;
  }

  function refreshCsrfFromHtml(html) {
    var match = /<meta name="csrf-token" content="([^"]+)"/.exec(html || "");
    if (!match) return false;
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta) meta.setAttribute("content", match[1]);
    return true;
  }

  function openDb() {
    if (dbPromise) return dbPromise;
    dbPromise = new Promise(function (resolve, reject) {
      if (!window.indexedDB) {
        reject(new Error("IndexedDB is not available."));
        return;
      }
      var req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = function () {
        var db = req.result;
        if (!db.objectStoreNames.contains("pending_captures")) {
          db.createObjectStore("pending_captures", { keyPath: "client_capture_uuid" });
        }
        if (!db.objectStoreNames.contains("pending_originals")) {
          db.createObjectStore("pending_originals", { keyPath: "client_original_uuid" });
        }
      };
      req.onsuccess = function () {
        resolve(req.result);
      };
      req.onerror = function () {
        reject(req.error || new Error("IndexedDB could not open."));
      };
    });
    return dbPromise;
  }

  function txDone(tx) {
    return new Promise(function (resolve, reject) {
      tx.oncomplete = function () {
        resolve();
      };
      tx.onerror = function () {
        reject(tx.error || new Error("IndexedDB transaction failed."));
      };
      tx.onabort = function () {
        reject(tx.error || new Error("IndexedDB transaction aborted."));
      };
    });
  }

  function isQuotaError(err) {
    if (!err) return false;
    var name = String(err.name || "");
    var message = String(err.message || "");
    return (
      name === "QuotaExceededError" ||
      name === "NS_ERROR_DOM_QUOTA_REACHED" ||
      /quota/i.test(message)
    );
  }

  function persistFailure(stage, err) {
    var wrapped = new Error((err && err.message) || "IndexedDB persist failed.");
    wrapped.stage = isQuotaError(err) ? "quota" : stage;
    wrapped.causeName = (err && err.name) || "";
    return wrapped;
  }

  function logFieldPersistFailure(err) {
    try {
      console.warn("Field capture local persist failed", {
        stage: (err && err.stage) || "idb_put",
        name: (err && (err.causeName || err.name)) || "",
        message: String((err && err.message) || "").slice(0, 180),
      });
    } catch (ignored) {
      /* diagnostic only */
    }
  }

  function bytesFromBlob(source, stage) {
    if (!source || typeof source.arrayBuffer !== "function") {
      return Promise.reject(
        persistFailure(stage, new Error("Binary byte read is not available."))
      );
    }
    return source.arrayBuffer().then(
      function (buffer) {
        return new Uint8Array(buffer);
      },
      function (err) {
        throw persistFailure(stage, err);
      }
    );
  }

  function bytesFromImageFile(source) {
    return bytesFromBlob(source, "IMAGE_ARRAYBUFFER_READ");
  }

  function normalizeImageOriginals(originals) {
    var chain = Promise.resolve();
    originals.forEach(function (row) {
      chain = chain.then(function () {
        if ((row.kind !== "image" && row.kind !== "audio") || !row.blob) return;
        var stage = row.kind === "audio" ? "AUDIO_ARRAYBUFFER_READ" : "IMAGE_ARRAYBUFFER_READ";
        return bytesFromBlob(row.blob, stage).then(function (bytes) {
          row.bytes = bytes;
          delete row.blob;
        });
      });
    });
    return chain;
  }

  function fileBlobForUpload(original) {
    if (original.kind === "image" || original.kind === "audio") {
      var reconstructStage =
        original.kind === "audio" ? "AUDIO_BLOB_RECONSTRUCT" : "IMAGE_BLOB_RECONSTRUCT";
      if (!original.bytes) {
        throw persistFailure(
          reconstructStage,
          new Error("Pending " + original.kind + " bytes are missing.")
        );
      }
      try {
        return new Blob([original.bytes], { type: original.mime || "" });
      } catch (err) {
        throw persistFailure(reconstructStage, err);
      }
    }
    if (original.blob) return original.blob;
    throw persistFailure("MULTIPART_PREPARE", new Error("Pending binary original is missing."));
  }

  function putStore(storeName, value) {
    var putStage =
      storeName === "pending_originals" ? "INDEXEDDB_PENDING_ORIGINAL_PUT" : "idb_put";
    return openDb()
      .then(
        function (db) {
          var tx = db.transaction(storeName, "readwrite");
          tx.objectStore(storeName).put(value);
          return txDone(tx);
        },
        function (err) {
          throw persistFailure("idb_open", err);
        }
      )
      .catch(function (err) {
        if (err && err.stage) throw err;
        throw persistFailure(putStage, err);
      });
  }

  function deleteStore(storeName, key) {
    return openDb().then(function (db) {
      var tx = db.transaction(storeName, "readwrite");
      tx.objectStore(storeName).delete(key);
      return txDone(tx);
    });
  }

  function getAllStore(storeName) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(storeName, "readonly");
        var req = tx.objectStore(storeName).getAll();
        req.onsuccess = function () {
          resolve(req.result || []);
        };
        req.onerror = function () {
          reject(req.error);
        };
      });
    });
  }

  function wipePending() {
    return openDb().then(function (db) {
      var tx = db.transaction(["pending_captures", "pending_originals"], "readwrite");
      tx.objectStore("pending_captures").clear();
      tx.objectStore("pending_originals").clear();
      return txDone(tx);
    });
  }

  function newUuid() {
    if (window.crypto && typeof crypto.randomUUID === "function") {
      return crypto.randomUUID();
    }
    if (window.crypto && typeof crypto.getRandomValues === "function") {
      var bytes = new Uint8Array(16);
      crypto.getRandomValues(bytes);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      var hex = "";
      var i;
      for (i = 0; i < bytes.length; i += 1) {
        hex += (bytes[i] + 256).toString(16).slice(-2);
      }
      return (
        hex.slice(0, 8) +
        "-" +
        hex.slice(8, 12) +
        "-" +
        hex.slice(12, 16) +
        "-" +
        hex.slice(16, 20) +
        "-" +
        hex.slice(20, 32)
      );
    }
    throw new Error(FIELD_COPY.captureStartFailed);
  }

  function jsonHeaders() {
    return {
      "Content-Type": "application/json",
      "X-CSRFToken": csrfToken(),
    };
  }

  function postJson(url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: jsonHeaders(),
      body: JSON.stringify(body),
    });
  }

  function postForm(url, form) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRFToken": csrfToken() },
      body: form,
    });
  }

  function refreshCsrf() {
    return fetch(window.location.pathname, {
      method: "GET",
      credentials: "same-origin",
      headers: { Accept: "text/html" },
    }).then(function (response) {
      return response.text().then(function (html) {
        refreshCsrfFromHtml(html);
        return response;
      });
    });
  }

  function isCsrfFailure(response, payload) {
    if (response.status !== 400) return false;
    var err = (payload && payload.error) || "";
    return /csrf/i.test(err) || /token/i.test(err);
  }

  function parseJsonSafe(response) {
    return response.text().then(function (text) {
      if (!text) return {};
      try {
        return JSON.parse(text);
      } catch (err) {
        return { error: text.slice(0, 180) };
      }
    });
  }

  function requestOnce(send) {
    return send().then(function (response) {
      return parseJsonSafe(response).then(function (payload) {
        if (isCsrfFailure(response, payload)) {
          return refreshCsrf().then(function () {
            return send().then(function (retry) {
              return parseJsonSafe(retry).then(function (body) {
                return { response: retry, payload: body };
              });
            });
          });
        }
        return { response: response, payload: payload };
      });
    });
  }

  function clearFieldCache() {
    if (!navigator.serviceWorker || !navigator.serviceWorker.controller) {
      return Promise.resolve();
    }
    return new Promise(function (resolve) {
      var timer = window.setTimeout(resolve, 1500);
      function onMessage(event) {
        if (!event.data || event.data.type !== "field-cache-cleared") return;
        window.clearTimeout(timer);
        navigator.serviceWorker.removeEventListener("message", onMessage);
        resolve();
      }
      navigator.serviceWorker.addEventListener("message", onMessage);
      navigator.serviceWorker.controller.postMessage({ type: "clear-field-cache" });
    });
  }

  function bindLogout() {
    var form = document.getElementById("field-logout-form");
    if (!form) return;
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var proceed = function () {
        clearFieldCache().then(function () {
          form.submit();
        });
      };
      getAllStore("pending_captures")
        .then(function (captures) {
          if (captures.length && !window.confirm(FIELD_COPY.logoutConfirm)) {
            return;
          }
          return wipePending().then(proceed);
        })
        .catch(proceed);
    });
  }

  function formatWhen(value) {
    if (!value) return "";
    var parsed = new Date(value);
    if (isNaN(parsed.getTime())) return "";
    return parsed.toLocaleString();
  }

  function renderPending(captures, originals) {
    var list = document.getElementById("field-pending-list");
    if (!list) return;
    list.textContent = "";
    captures.forEach(function (capture) {
      var item = document.createElement("li");
      item.className = "field-recent-item";
      var meta = document.createElement("p");
      meta.className = "field-recent-meta";
      meta.textContent = (capture.kind === "receipt" ? "Unsent receipt · " : "Unsent · ") + formatWhen(capture.capture_started_at);
      item.appendChild(meta);
      var rows = originals.filter(function (row) {
        return row.client_capture_uuid === capture.client_capture_uuid;
      });
      var note = capture.text || "";
      rows.forEach(function (row) {
        if (row.kind === "text" && row.text_body) note = note || row.text_body;
      });
      if (note) {
        var body = document.createElement("p");
        body.textContent = note;
        item.appendChild(body);
      }
      rows.forEach(function (row) {
        if (row.kind !== "image" || !row.bytes) return;
        var img = document.createElement("img");
        img.className = "field-thumb";
        img.alt = "Unsent photo";
        try {
          img.src = URL.createObjectURL(new Blob([row.bytes], { type: row.mime || "image/jpeg" }));
        } catch (err) {
          return;
        }
        item.appendChild(img);
      });
      var mark = document.createElement("p");
      mark.className = "field-muted";
      mark.textContent = "Unsent";
      item.appendChild(mark);
      list.appendChild(item);
    });
  }

  function updateRetryPanel() {
    var panel = document.getElementById("field-retry-panel");
    var count = document.getElementById("field-retry-count");
    var link = document.getElementById("field-retry-link");
    if (!panel || !count) return Promise.resolve();
    return getAllStore("pending_captures")
      .then(function (captures) {
        if (!captures.length) {
          panel.hidden = true;
          rememberPending(false);
          return;
        }
        return getAllStore("pending_originals").then(function (originals) {
          rememberPending(true);
          panel.hidden = false;
          count.textContent =
            captures.length === 1
              ? FIELD_COPY.retryOne
              : captures.length + FIELD_COPY.retryManySuffix;
          renderPending(captures, originals || []);
          if (link) {
            var first = captures[0];
            link.href = "/field/projects/" + first.project_id + "/capture";
          }
        });
      })
      .catch(function () {
        panel.hidden = true;
      });
  }

  function rememberPending(hasPending) {
    try {
      if (hasPending) {
        localStorage.setItem(PENDING_KEY, "1");
      } else {
        localStorage.removeItem(PENDING_KEY);
      }
    } catch (err) {
      /* hint only */
    }
  }

  function rememberProject(projectId) {
    try {
      sessionStorage.setItem(SESSION_PROJECT_KEY, String(projectId));
      localStorage.setItem(LAST_PROJECT_KEY, String(projectId));
    } catch (err) {
      /* hint only */
    }
  }

  function pendingForOtherProject(projectId) {
    return getAllStore("pending_captures").then(function (rows) {
      return rows.filter(function (row) {
        return String(row.project_id) !== String(projectId);
      });
    });
  }

  function pickAudioType() {
    if (!window.MediaRecorder || typeof MediaRecorder.isTypeSupported !== "function") {
      return "";
    }
    for (var i = 0; i < AUDIO_TYPES.length; i += 1) {
      if (MediaRecorder.isTypeSupported(AUDIO_TYPES[i])) return AUDIO_TYPES[i];
    }
    return "";
  }

  function enableVoice() {
    var record = document.getElementById("field-record");
    var note = document.getElementById("field-voice-note");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      if (record) record.disabled = true;
      if (note) note.textContent = "Voice capture is not available on this phone. Photo and text still work.";
      return;
    }
    if (record) {
      record.addEventListener("click", startRecord);
    }
    var stop = document.getElementById("field-stop");
    if (stop) stop.addEventListener("click", stopRecord);
    var discard = document.getElementById("field-discard-audio");
    if (discard) discard.addEventListener("click", discardAudio);
  }

  function startRecord() {
    var note = document.getElementById("field-voice-note");
    var start = document.getElementById("field-record");
    if (start.hidden || start.disabled || savingCapture) return;
    recordingPending = true;
    start.disabled = true;
    var acquired = null;
    if (note) note.textContent = "";
    navigator.mediaDevices
      .getUserMedia({ audio: true })
      .then(function (stream) {
        acquired = stream;
        var type = pickAudioType();
        recorder = type ? new MediaRecorder(stream, { mimeType: type }) : new MediaRecorder(stream);
        recordedMime = recorder.mimeType || type || "audio/mp4";
        var chunks = [];
        recorder.ondataavailable = function (event) {
          if (event.data && event.data.size) chunks.push(event.data);
        };
        recorder.onstop = function () {
          stream.getTracks().forEach(function (track) {
            track.stop();
          });
          recordingPending = false;
          if (!chunks.length) {
            start.disabled = false;
            if (note) note.textContent = "No audio was recorded. Try recording again.";
            return;
          }
          recordedBlob = new Blob(chunks, { type: recordedMime });
          var preview = document.getElementById("field-audio-preview");
          if (preview) {
            preview.src = URL.createObjectURL(recordedBlob);
            preview.hidden = false;
          }
          var discard = document.getElementById("field-discard-audio");
          if (discard) discard.hidden = false;
          start.disabled = false;
        };
        recorder.start();
        document.getElementById("field-record").hidden = true;
        document.getElementById("field-stop").hidden = false;
        if (note) note.textContent = "Recording…";
      })
      .catch(function (error) {
        // Permission can succeed even when the device cannot start the recorder.
        if (acquired) acquired.getTracks().forEach(function (track) { track.stop(); });
        recordingPending = false;
        var denied = !acquired && error && (error.name === "NotAllowedError" || error.name === "SecurityError");
        start.disabled = Boolean(denied);
        if (note) note.textContent = denied
          ? "Microphone permission was denied. Photo and text still work."
          : "Recording could not start. Try again or use a photo or text.";
      });
  }

  function stopRecord() {
    if (recorder && recorder.state !== "inactive") recorder.stop();
    document.getElementById("field-record").hidden = false;
    document.getElementById("field-stop").hidden = true;
    var note = document.getElementById("field-voice-note");
    if (note) note.textContent = "";
  }

  function discardAudio() {
    recordedBlob = null;
    var preview = document.getElementById("field-audio-preview");
    if (preview) {
      preview.removeAttribute("src");
      preview.hidden = true;
    }
    var discard = document.getElementById("field-discard-audio");
    if (discard) discard.hidden = true;
  }

  function addPhoto(file) {
    photos.push(file);
    renderPhotos();
  }

  function renderPhotos() {
    var list = document.getElementById("field-photo-list");
    if (!list) return;
    list.innerHTML = "";
    photos.forEach(function (file, index) {
      var item = document.createElement("li");
      var img = document.createElement("img");
      img.alt = file.name || "Photo " + (index + 1);
      img.src = URL.createObjectURL(file);
      var remove = document.createElement("button");
      remove.type = "button";
      remove.className = "field-btn field-btn-ghost";
      remove.textContent = "Remove photo";
      remove.addEventListener("click", function () {
        photos.splice(index, 1);
        renderPhotos();
      });
      item.appendChild(img);
      item.appendChild(remove);
      list.appendChild(item);
    });
  }

  function bindFiles() {
    var take = document.getElementById("field-take-photo");
    var choose = document.getElementById("field-choose-photo");
    if (take) {
      take.addEventListener("change", function () {
        if (take.files && take.files[0]) addPhoto(take.files[0]);
        take.value = "";
      });
    }
    if (choose) {
      choose.addEventListener("change", function () {
        Array.prototype.forEach.call(choose.files || [], addPhoto);
        choose.value = "";
      });
    }
  }

  function persistCapture(capture, originals) {
    // Make the complete draft visible to retry in one transaction.
    return openDb().then(function (db) {
      var tx = db.transaction(["pending_captures", "pending_originals"], "readwrite");
      try {
        tx.objectStore("pending_captures").put(capture);
        originals.forEach(function (row) { tx.objectStore("pending_originals").put(row); });
      } catch (err) {
        tx.abort();
        throw persistFailure("INDEXEDDB_PENDING_ORIGINAL_PUT", err);
      }
      return txDone(tx);
    });
  }

  function markNeedsRetry(capture, originals) {
    capture.state = "needs_retry";
    rememberPending(true);
    var chain = putStore("pending_captures", capture);
    originals.forEach(function (row) {
      if (row.state !== "acked") {
        row.state = "needs_retry";
        chain = chain.then(function () {
          return putStore("pending_originals", row);
        });
      }
    });
    return chain;
  }

  function postEvent(projectId, capture) {
    var url = "/api/v1/projects/" + projectId + "/field-events";
    return requestOnce(function () {
      return postJson(url, { client_capture_uuid: capture.client_capture_uuid });
    }).then(function (result) {
      if (result.response.status === 401) {
        window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname);
        throw new Error("Sign in required.");
      }
      if (result.response.status !== 201 && result.response.status !== 200) {
        throw new Error(result.payload.error || FIELD_COPY.eventSaveFailed);
      }
      capture.server_event_id = result.payload.id;
      capture.state = "saving";
      return putStore("pending_captures", capture).then(function () {
        return result.payload;
      });
    });
  }

  function postOriginal(projectId, eventId, original) {
    var url =
      "/api/v1/projects/" + projectId + "/field-events/" + eventId + "/originals";
    return requestOnce(function () {
      if (original.kind === "text") {
        return postJson(url, {
          kind: "text",
          text: original.text_body,
          client_original_uuid: original.client_original_uuid,
        });
      }
      var form = new FormData();
      form.append("kind", original.kind);
      form.append("client_original_uuid", original.client_original_uuid);
      var fileBlob = fileBlobForUpload(original);
      form.append("file", fileBlob, original.filename || "capture");
      return postForm(url, form);
    }).then(function (result) {
      if (result.response.status === 401) {
        window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname);
        throw new Error("Sign in required.");
      }
      if (result.response.status !== 201 && result.response.status !== 200) {
        throw new Error(result.payload.error || FIELD_COPY.originalSaveFailed);
      }
      original.state = "acked";
      return deleteStore("pending_originals", original.client_original_uuid);
    });
  }

  function finishCapture(capture, originals) {
    var pending = originals.filter(function (row) {
      return row.state !== "acked";
    });
    if (pending.length) {
      return markNeedsRetry(capture, pending).then(function () {
        var text = failureStatus();
        setFeedback(text, navigator.onLine ? "needs_retry" : "saved_local");
        setStatus(text);
      });
    }
    if (capture.kind === "receipt") {
      return registerReceipt(capture);
    }
    return deleteStore("pending_captures", capture.client_capture_uuid).then(function () {
      setFeedback(FIELD_COPY.saved, "saved");
      setStatus(FIELD_COPY.saved);
    });
  }

  // Add Receipt (Magnificent Seven, 25 Oct 2026): the photo is an ordinary capture; once it has reached the
  // office, the receipt itself is registered. Until then (and if that answer is lost) the capture stays on this
  // phone and is retried like any other: the office answers the same receipt again, never a second one.
  function registerReceipt(capture) {
    var receipt = capture.receipt || {};
    return requestOnce(function () {
      return postJson("/field/receipts/register", {
        client_capture_uuid: capture.client_capture_uuid,
        supplier: receipt.supplier || "",
        amount: receipt.amount || "",
        note: receipt.note || "",
      });
    }).then(function (result) {
      if (result.response.status === 401) {
        window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname);
        throw new Error("Sign in required.");
      }
      if (result.response.status !== 201 && result.response.status !== 200) {
        throw new Error(result.payload.error || "The receipt could not be saved.");
      }
      return deleteStore("pending_captures", capture.client_capture_uuid).then(function () {
        var text = "Receipt " + (result.payload.number || "") + " saved. The office has it.";
        setFeedback(text, "saved");
        setStatus(text);
        var list = document.querySelector("[data-field-my-receipts] .field-status-list");
        if (list && result.payload.url) {
          var item = document.createElement("li");
          var link = document.createElement("a");
          link.href = result.payload.url;
          link.textContent = (result.payload.number || "Receipt") + " · just now";
          item.appendChild(link);
          item.appendChild(document.createElement("br"));
          var tag = document.createElement("span");
          tag.className = "field-status-tag";
          tag.textContent = result.payload.status || "Sent to the office";
          item.appendChild(tag);
          list.insertBefore(item, list.firstChild);
        }
      });
    }).catch(function (err) {
      capture.state = "needs_retry";
      capture.last_error = String((err && err.message) || "").slice(0, 200);
      rememberPending(true);
      return putStore("pending_captures", capture).then(function () {
        var text = navigator.onLine ? (capture.last_error || FIELD_COPY.needsRetry) : FIELD_COPY.savedOnPhone;
        setFeedback(text, navigator.onLine ? "needs_retry" : "saved_local");
        setStatus(text);
      });
    });
  }

  function failureStatus() {
    return navigator.onLine ? FIELD_COPY.needsRetry : FIELD_COPY.savedOnPhone;
  }

  function uploadCapture(capture, originals) {
    if (navigator.onLine) {
      setFeedback(FIELD_COPY.saving, "saving");
      setStatus(FIELD_COPY.saving);
    } else {
      setFeedback(FIELD_COPY.savedOnPhone, "saved_local");
      setStatus(FIELD_COPY.savedOnPhone);
    }
    capture.state = "saving";
    return putStore("pending_captures", capture)
      .then(function () {
        return postEvent(capture.project_id, capture);
      })
      .then(function () {
        var chain = Promise.resolve();
        originals.forEach(function (row) {
          chain = chain.then(function () {
            if (row.state === "acked") return;
            row.state = "saving";
            return putStore("pending_originals", row).then(function () {
              return postOriginal(capture.project_id, capture.server_event_id, row);
            });
          });
        });
        return chain;
      })
      .then(function () {
        return finishCapture(capture, originals);
      })
      .catch(function () {
        return markNeedsRetry(capture, originals).then(function () {
          var text = failureStatus();
          setFeedback(text, navigator.onLine ? "needs_retry" : "saved_local");
          setStatus(text);
        });
      })
      .then(function () {
        // The pending panel was drawn before the upload ("1 pending on this phone · Unsent"). Redraw it
        // from the phone's store now that the server has confirmed (or refused) the capture, so a saved
        // capture is no longer shown as unsent (defect 8, 21 Oct 2026).
        return updateRetryPanel();
      });
  }

  // One sync at a time, and no wake-up is lost (6 Nov 2026). A wake-up (back online, a save, opening the page) that
  // arrives while a sync runs used to be dropped: if that sync then failed, the capture stayed "still on this phone"
  // until the next one. Now it is remembered and the sync runs once more when the current one ends. Captures already
  // acknowledged are gone from the phone's queue by then, and the office keys every capture by its client id, so a
  // second pass never sends anything twice.
  var syncAgain = false;
  function syncAllPending() {
    if (!navigator.onLine) return Promise.resolve();
    if (syncing) {
      syncAgain = true;
      return Promise.resolve();
    }
    syncing = true;
    syncAgain = false;
    return openDb()
      .then(function () {
        persistenceReady = true;
        return getAllStore("pending_captures");
      })
      .then(function (captures) {
        if (!captures.length) return;
        return getAllStore("pending_originals").then(function (originals) {
          var chain = Promise.resolve();
          captures.forEach(function (capture) {
            chain = chain.then(function () {
              var rows = originals.filter(function (row) {
                return row.client_capture_uuid === capture.client_capture_uuid;
              });
              return uploadCapture(capture, rows);
            });
          });
          return chain;
        });
      })
      .catch(function () {
        /* each capture records its own failure; the queue is shown below */
      })
      .then(function () {
        syncing = false;
        var again = syncAgain;
        syncAgain = false;
        return updateRetryPanel().then(function () {
          if (again) return syncAllPending();
        });
      });
  }

  function receiptMode() {
    var root = document.querySelector(".field-capture");
    return !!root && root.getAttribute("data-capture-kind") === "receipt";
  }

  // Reject uncorrectable queued amounts before attaching a receipt photo.
  // Mirror parse_money without numeric conversion. The server validates again.
  function validReceiptAmount(raw) {
    var value = raw.trim().replace(/ /g, "");
    if (!value) return true;
    var match = /^\$?((?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)?)(?:\.([0-9]+))?$/.exec(value);
    if (!match || !(match[1] || match[2])) return false;
    var whole = match[1].replace(/,/g, "").replace(/^0+/, "");
    return whole.length <= 12 && !/[1-9]/.test((match[2] || "").slice(2));
  }

  function saveNew(projectId) {
    if (savingCapture) return;
    if (recordingPending) {
      setFeedback("Stop recording and wait for the preview before saving.");
      return;
    }
    var text = (document.getElementById("field-text").value || "").trim();
    var receipt = null;
    if (receiptMode()) {
      var pick = document.getElementById("field-receipt-project");
      projectId = pick ? pick.value : "";
      if (!projectId) {
        setFeedback("Choose the job, or Shop / Company Expense.");
        return;
      }
      if (!photos.length) {
        setFeedback("Take a photo of the receipt first.");
        return;
      }
      var amountField = document.getElementById("field-receipt-amount");
      if (amountField && !validReceiptAmount(amountField.value)) {
        setFeedback("Enter the amount in dollars and cents, for example 84.75, or leave it blank.");
        amountField.focus();
        return;
      }
      rememberProject(projectId);
      receipt = {
        supplier: ((document.getElementById("field-receipt-supplier") || {}).value || "").trim(),
        amount: ((document.getElementById("field-receipt-amount") || {}).value || "").trim(),
        note: text,
      };
      text = "";
    }
    if (!text && !recordedBlob && !photos.length) {
      setFeedback(FIELD_COPY.addBeforeSave);
      return;
    }
    if (!persistenceReady) {
      setFeedback("Cannot safely keep this capture on this phone. Try photo or text later, or free storage.");
      return;
    }
    var captureUuid;
    var originals = [];
    try {
      captureUuid = newUuid();
      if (text) {
        originals.push({
          client_original_uuid: newUuid(),
          client_capture_uuid: captureUuid,
          kind: "text",
          text_body: text,
          filename: "note.txt",
          mime: "text/plain",
          state: "pending",
        });
      }
      if (recordedBlob) {
        originals.push({
          client_original_uuid: newUuid(),
          client_capture_uuid: captureUuid,
          kind: "audio",
          blob: recordedBlob,
          filename: recordedMime.indexOf("webm") !== -1 ? "note.webm" : "note.m4a",
          mime: recordedMime,
          state: "pending",
        });
      }
      photos.forEach(function (file, index) {
        originals.push({
          client_original_uuid: newUuid(),
          client_capture_uuid: captureUuid,
          kind: "image",
          blob: file,
          filename: file.name || "photo-" + (index + 1) + ".jpg",
          mime: file.type || "image/jpeg",
          state: "pending",
        });
      });
    } catch (err) {
      setFeedback("Unable to prepare this capture for saving. Please retry.");
      return;
    }
    var capture = {
      client_capture_uuid: captureUuid,
      project_id: projectId,
      capture_started_at: new Date().toISOString(),
      server_event_id: null,
      state: "draft_local",
      text: text || null,
    };
    if (receipt) {
      capture.kind = "receipt";
      capture.receipt = receipt;
    }
    savingCapture = true;
    var held = document.querySelectorAll(".field-capture input:enabled, .field-capture select:enabled, .field-capture textarea:enabled, .field-capture button:enabled");
    held.forEach(function (node) { node.disabled = true; });
    normalizeImageOriginals(originals)
      .then(function () {
        return persistCapture(capture, originals);
      })
      .then(function () {
        // The local queue owns retries from this point. Another press must not
        // create a fresh event for this same draft, even when offline.
        rememberPending(true);
        document.getElementById("field-text").value = "";
        ["field-receipt-supplier", "field-receipt-amount"].forEach(function (id) {
          var node = document.getElementById(id);
          if (node) node.value = "";
        });
        discardAudio();
        photos = [];
        renderPhotos();
        return updateRetryPanel();
      })
      .then(function () {
        return uploadCapture(capture, originals);
      })
      .catch(function (err) {
        logFieldPersistFailure(err);
        setFeedback("Cannot safely keep this capture on this phone. Try photo or text later, or free storage.");
        setStatus("");
      })
      .finally(function () {
        held.forEach(function (node) { node.disabled = false; });
        savingCapture = false;
      });
  }

  function initCapture() {
    var root = document.querySelector(".field-capture");
    if (!root) return;
    var projectId = root.getAttribute("data-project-id");
    if (receiptMode()) {
      bindFiles();
      var saveReceipt = document.getElementById("field-save");
      if (saveReceipt) {
        saveReceipt.addEventListener("click", function () {
          saveNew(projectId);
        });
      }
      syncAllPending();
      return;
    }
    rememberProject(projectId);
    pendingForOtherProject(projectId).then(function (other) {
      if (!other.length) return;
      var first = other[0];
      if (
        window.confirm(FIELD_COPY.otherProjectPending)
      ) {
        window.location.href = "/field/projects/" + first.project_id + "/capture";
        return;
      }
      if (window.confirm(FIELD_COPY.discardOtherPending)) {
        return getAllStore("pending_originals").then(function (originals) {
          var chain = Promise.resolve();
          other.forEach(function (capture) {
            chain = chain.then(function () {
              return deleteStore("pending_captures", capture.client_capture_uuid);
            });
            originals.forEach(function (row) {
              if (row.client_capture_uuid === capture.client_capture_uuid) {
                chain = chain.then(function () {
                  return deleteStore("pending_originals", row.client_original_uuid);
                });
              }
            });
          });
          return chain;
        });
      }
    });
    enableVoice();
    bindFiles();
    var save = document.getElementById("field-save");
    if (save) {
      save.addEventListener("click", function () {
        saveNew(projectId);
      });
    }
    syncAllPending();
  }

  function initTimeForm() {
    var element = document.getElementById("field-time-element");
    var activity = document.getElementById("field-time-activity");
    var extraToggle = document.getElementById("field-time-extra-toggle");
    var extra = document.getElementById("field-time-extra");
    if (element && activity) {
      // iPhone Safari ignores `hidden` on <option>, so every job's work showed under every work item
      // (22 Oct 2026). Keep the full list and put back only the work of the chosen item.
      var allOptions = Array.prototype.slice.call(activity.options);
      function filterActivities() {
        var selected = element.value;
        var keep = activity.value;
        while (activity.options.length) activity.remove(0);
        allOptions.forEach(function (option) {
          if (!option.value || option.getAttribute("data-element-id") === selected) {
            option.hidden = false;
            activity.add(option);
          }
        });
        activity.value = keep;
        if (activity.value !== keep) activity.value = "";
      }
      element.addEventListener("change", filterActivities);
      filterActivities();
      Array.prototype.forEach.call(
        document.querySelectorAll(".field-time-recent-btn"),
        function (button) {
          button.addEventListener("click", function () {
            element.value = button.getAttribute("data-element-id") || "";
            filterActivities();
            activity.value = button.getAttribute("data-activity-id") || "";
            if (!activity.value) {
              // Scheduled as a whole work item (no single work): pick its only work, or show the
              // Work box so the person chooses one (22 Oct 2026, "Work not found").
              var choices = Array.prototype.filter.call(activity.options, function (o) { return !!o.value; });
              if (choices.length === 1) activity.value = choices[0].value;
              var box = document.getElementById("field-time-other-work");
              var toggle = document.getElementById("field-time-other-toggle");
              if (box) box.removeAttribute("hidden");
              if (toggle) {
                toggle.setAttribute("aria-expanded", "true");
                toggle.setAttribute("hidden", "hidden");
              }
              if (!activity.value) activity.focus();
            }
          });
        }
      );
    }
    var otherToggle = document.getElementById("field-time-other-toggle");
    var otherWork = document.getElementById("field-time-other-work");
    if (otherToggle && otherWork) {
      otherToggle.addEventListener("click", function () {
        otherWork.removeAttribute("hidden");
        otherToggle.setAttribute("aria-expanded", "true");
        otherToggle.setAttribute("hidden", "hidden");
      });
    }
    if (extraToggle && extra) {
      extraToggle.addEventListener("click", function () {
        var open = extra.hasAttribute("hidden");
        // Hidden extra-work values must never reclassify regular hours.
        extra.disabled = !open;
        extra.hidden = !open;
        extraToggle.setAttribute("aria-expanded", String(open));
        extraToggle.textContent = open ? "Cancel extra work" : "+ Extra work";
      });
    }
  }

  function initRequestForms() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-client-uuid]"), function (input) {
      if (!input.value) {
        try {
          input.value = newUuid();
        } catch (err) {
          /* the server still accepts the form; only the repeat check is lost */
        }
      }
    });
    Array.prototype.forEach.call(document.querySelectorAll("form[data-field-request-form]"), function (form) {
      form.addEventListener("submit", function () {
        var button = form.querySelector("button[type=submit]");
        if (button) {
          window.setTimeout(function () {
            button.disabled = true;
            button.textContent = "Sending…";
          }, 0);
        }
      });
    });
  }

  function init() {
    bindLogout();
    initTimeForm();
    initRequestForms();
    window.addEventListener("online", function () {
      syncAllPending();
    });
    if (document.querySelector(".field-capture")) {
      openDb()
        .then(function () {
          persistenceReady = true;
          setStatus("");
          updateRetryPanel();
          initCapture();
        })
        .catch(function (err) {
          persistenceReady = false;
          logFieldPersistFailure(persistFailure("idb_open", err));
          setFeedback("Cannot safely keep this capture on this phone. Try photo or text later, or free storage.");
          var save = document.getElementById("field-save");
          if (save) save.disabled = true;
          bindLogout();
          enableVoice();
          bindFiles();
        });
      return;
    }
    var retryPanel = document.getElementById("field-retry-panel");
    if (!retryPanel) return;
    var hasPending = false;
    try {
      hasPending = window.localStorage.getItem(PENDING_KEY) === "1";
    } catch (err) {
      hasPending = false;
    }
    if (!hasPending) return;
    window.setTimeout(function () {
      openDb()
        .then(function () {
          persistenceReady = true;
          return updateRetryPanel().then(function () {
            return syncAllPending();
          });
        })
        .catch(function () {
          retryPanel.hidden = true;
        });
    }, 0);
  }

  // Schedule freshness (Joel, 19 Oct 2026). No timers and no polling: the phone checks only when a Field
  // page is opened again, comes back to the foreground, or the connection returns.
  var SCHEDULE_PAGES = { today: true, week: true, month: true, "company-today": true };
  var STALE_AFTER_MS = 2 * 60 * 1000;
  var RELOAD_GUARD_KEY = "calibai-field-last-fresh-reload";

  function initFreshness() {
    var body = document.body;
    if (!body) return;
    var banner = document.getElementById("field-offline-banner");
    var page = body.getAttribute("data-field-page") || "";
    var renderedAt = Date.parse(body.getAttribute("data-rendered-at") || "");
    var offlineCopy = body.getAttribute("data-field-copy") === "offline";
    var schedulePage = SCHEDULE_PAGES[page] === true;

    function showBanner() {
      if (!banner) return;
      var when = banner.querySelector("[data-field-saved-at]");
      if (when && !isNaN(renderedAt)) {
        when.textContent = new Date(renderedAt).toLocaleString([], {
          weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
        });
        when.textContent = "on " + when.textContent;
      }
      banner.hidden = false;
    }

    function stale() {
      return offlineCopy || isNaN(renderedAt) || Date.now() - renderedAt > STALE_AFTER_MS;
    }

    function reloadForCurrentSchedule() {
      try {
        var last = parseInt(window.sessionStorage.getItem(RELOAD_GUARD_KEY) || "0", 10);
        if (Date.now() - last < 30000) return; // never loop if the office is unreachable
        window.sessionStorage.setItem(RELOAD_GUARD_KEY, String(Date.now()));
      } catch (err) {
        // Private browsing without storage: reload once anyway.
      }
      window.location.reload();
    }

    function checkFreshness() {
      if (navigator.onLine === false) {
        showBanner();
        return;
      }
      if (schedulePage && stale()) reloadForCurrentSchedule();
    }

    if (offlineCopy || navigator.onLine === false) showBanner();
    window.addEventListener("offline", showBanner);
    window.addEventListener("online", function () {
      if (schedulePage && offlineCopy) {
        reloadForCurrentSchedule();
      } else if (banner && !offlineCopy) {
        banner.hidden = true;
      }
    });
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") checkFreshness();
    });
    window.addEventListener("pageshow", function (event) {
      if (event.persisted) checkFreshness();
    });
  }

  function start() {
    initFreshness();
    init();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
