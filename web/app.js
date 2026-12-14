const form = document.querySelector("#composer");
const questionField = document.querySelector("#question");
const sendButton = document.querySelector("#send-button");
const searchMode = document.querySelector("#search-mode");
const history = document.querySelector("#history");
const welcome = document.querySelector("#welcome");
const scrollArea = document.querySelector("#chat-scroll");
const libraryItems = document.querySelector("#library-items");
const dialog = document.querySelector("#source-dialog");
const dialogLabel = document.querySelector("#dialog-label");
const dialogTitle = document.querySelector("#dialog-title");
const dialogContent = document.querySelector("#dialog-content");
const uploadDialog = document.querySelector("#upload-dialog");
const uploadButton = document.querySelector("#upload-button");
const fileInput = document.querySelector("#upload-file");
const dropZone = document.querySelector("#drop-zone");
const uploadStatus = document.querySelector("#upload-status");
const scope = document.querySelector("#document-scope");
const scopeLabel = document.querySelector("#scope-label");
const preview = document.querySelector("#document-preview");
const manager = document.querySelector("#manager");
const browse = document.querySelector("#browse-handbook");
const fileList = document.querySelector("#file-list");
const filter = document.querySelector("#filter-docs");
const viewUploads = document.querySelector("#view-uploads");
const viewHandbook = document.querySelector("#view-handbook");
const notice = document.querySelector("#management-status");
const actionDialog = document.querySelector("#action-dialog");
const confirmAction = document.querySelector("#confirm-action");
const chatDialog = document.querySelector("#chat-dialog");
const deleteChatDialog = document.querySelector("#delete-chat-dialog");
const chatFilter = document.querySelector("#search-chats");
const savedChats = document.querySelector("#saved-chats");
const recentChats = document.querySelector("#recent-chats");
const memoryNote = document.querySelector("#memory-note");
const activeKey = "kb.active-chat";
const emptyAction = document.querySelector("#empty-action");
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

let documents = [];
let libraryFailed = false;
let request = null;
let selectedDocument = null;
let uploading = false;
let handbookView = false;
let loading = true;
let pendingAction = null;
let working = false;
let libraryVersion = 0;
let chatId = null;
let previousTurn = null;
let chatList = [];
let historyVersion = 0;
let openingChat = false;
let deletingChat = null;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function setActiveChat(id, turnId) {
  chatId = id;
  previousTurn = turnId;
  if (id) sessionStorage.setItem(activeKey, id);
  else sessionStorage.removeItem(activeKey);
  memoryNote.textContent = id ? "Ask a follow-up in this chat" : "Chats are saved on this computer";
  renderChats();
}

function chatButton(chat, details) {
  const button = element("button", "chat-link");
  button.type = "button";
  button.title = chat.title;
  button.setAttribute("aria-current", String(chat.id === chatId));
  button.append(element("span", "", chat.title));
  if (details) {
    const count = chat.turn_count + (chat.turn_count === 1 ? " question" : " questions");
    button.append(element("small", "", dateFormat.format(new Date(chat.updated_at)) + " · " + count));
  }
  button.disabled = Boolean(request) || openingChat || uploading;
  button.addEventListener("click", () => openChat(chat.id));
  return button;
}

function renderChats() {
  recentChats.replaceChildren(...chatList.slice(0, 5).map(chat => chatButton(chat, false)));
  if (!chatList.length) recentChats.append(element("p", "library-status", "No saved chats yet"));
  if (!chatDialog.open) return;
  const query = chatFilter.value.trim().toLowerCase();
  savedChats.replaceChildren();
  for (const chat of chatList.filter(item => item.title.toLowerCase().includes(query))) {
    const row = element("div", "saved-row");
    const remove = element("button", "quiet-button remove-chat", "Delete");
    remove.type = "button";
    remove.setAttribute("aria-label", "Delete chat " + chat.title);
    remove.disabled = Boolean(request) || openingChat || uploading;
    remove.addEventListener("click", () => {
      deletingChat = chat;
      document.querySelector("#delete-chat-name").textContent = chat.title;
      document.querySelector("#chat-delete-error").textContent = "";
      deleteChatDialog.showModal();
    });
    row.append(chatButton(chat, true), remove);
    savedChats.append(row);
  }
  if (!savedChats.childElementCount) {
    savedChats.append(element("p", "upload-note", query ? "No matching chats." : "No saved chats yet."));
  }
}

async function refreshChats() {
  const version = ++historyVersion;
  try {
    const response = await fetch("/api/chats");
    if (!response.ok) throw new Error();
    const chats = await response.json();
    if (version !== historyVersion) return;
    chatList = chats;
    renderChats();
  } catch {
    if (version !== historyVersion) return;
    recentChats.replaceChildren(element("p", "library-status", "History unavailable"));
    savedChats.replaceChildren(element("p", "upload-note", "Could not load chat history. Try again."));
  }
}

function newChat() {
  if (openingChat || request || uploading) return;
  if (!manager.hidden) navigate(false);
  setActiveChat(null, null);
  history.replaceChildren();
  questionField.value = "";
  selectDocument(null);
  scrollArea.scrollTop = 0;
  updateSendButton();
}

async function openChat(id, restoring = false) {
  if (request || uploading || (openingChat && !restoring)) return;
  chatDialog.close();
  if (!restoring && !manager.hidden) navigate(false);
  openingChat = true;
  updateSendButton();
  try {
    const response = await fetch("/api/chats/" + id);
    const data = await response.json();
    if (!response.ok) {
      if (response.status === 404) {
        if (id === chatId || restoring) {
          setActiveChat(null, null);
          history.replaceChildren();
          selectDocument(null);
        }
        refreshChats();
      }
      throw new Error(data.error);
    }
    const last = data.turns.at(-1);
    history.replaceChildren();
    questionField.value = "";
    for (const turn of data.turns) {
      appendMessage("user", turn.question, turn.scope?.title ?? "");
      const { bubble, content } = appendMessage("assistant", "");
      renderText(content, turn.answer);
      renderCitations(bubble, turn.citations);
    }
    setActiveChat(id, last.id);
    searchMode.value = last.search_mode;
    const selected = documents.find(doc => doc.path === last.scope?.path &&
      (doc.id ?? null) === last.scope.id);
    selectDocument(selected ?? null);
    if (last.scope && !selected) showUploadStatus("The previous source is unavailable. Searching all documents.");
    scrollToLatest();
  } catch (error) {
    showUploadStatus(error.message || "Could not open this chat.", true);
  } finally {
    openingChat = false;
    updateSendButton();
    if (!restoring && manager.hidden) questionField.focus({ preventScroll: true });
  }
}

async function deleteChat(event) {
  event.preventDefault();
  const chat = deletingChat;
  if (!chat) return;
  const submit = event.submitter;
  submit.disabled = true;
  try {
    const response = await fetch("/api/chats/" + chat.id, {
      method: "DELETE", headers: { "X-KB-Action": "delete-chat" },
    });
    if (!response.ok && response.status !== 404) throw new Error();
    historyVersion++;
    chatList = chatList.filter(item => item.id !== chat.id);
    if (chat.id === chatId) newChat();
    deleteChatDialog.close();
    renderChats();
  } catch {
    document.querySelector("#chat-delete-error").textContent = "Could not delete this chat. Please retry.";
  } finally {
    submit.disabled = false;
  }
}

function renderText(node, text) {
  for (const segment of text.split(/(\*\*[^*\n]+\*\*)/g)) {
    if (segment.startsWith("**") && segment.endsWith("**") && segment.length > 4) {
      node.append(element("strong", "", segment.slice(2, -2)));
    } else {
      node.append(segment);
    }
  }
}

function sourceSection(section, showHeading) {
  const block = element("section");
  const passage = element("p", "source-passage");
  renderText(passage, section.passage);
  if (showHeading) block.append(element("h3", "", section.heading));
  const doc = documents.find(({ path }) => path === section.source.split("#")[0]);
  if (doc?.ocr_pages?.includes(section.heading.split(" · ")[0])) {
    block.append(element("p", "ocr-label", "OCR · Check names and numbers against the scan."));
  }
  block.append(passage, element("code", "source-path", section.source));
  return block;
}

function openDialog(label, title, body) {
  dialogLabel.textContent = label;
  dialogTitle.textContent = title;
  dialogContent.replaceChildren(body);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}

function openDocument(documentEntry) {
  const content = document.createDocumentFragment();
  const action = element("button", "quiet-button scope-action", "Ask about this document");
  action.type = "button";
  action.addEventListener("click", () => {
    dialog.close();
    if (!manager.hidden) navigate(false);
    selectDocument(documentEntry);
  });
  content.append(action);
  for (const section of documentEntry.sections) content.append(sourceSection(section, true));
  openDialog("Documents", documentEntry.title, content);
}

function documentButton(documentEntry, showIcon) {
  const button = element("button");
  button.type = "button";
  if (showIcon) {
    const icon = element("span", "small-book");
    icon.setAttribute("aria-hidden", "true");
    button.append(icon);
  }
  button.append(documentEntry.title);
  button.addEventListener("click", () => openDocument(documentEntry));
  return button;
}

function displayPage() {
  const managing = location.pathname === "/documents";
  manager.hidden = !managing;
  scrollArea.hidden = managing;
  document.querySelector(".composer-area").hidden = managing;
  document.querySelector(".mobile-action").hidden = managing;
  document.querySelector("#page-title").textContent = managing ? "Documents" : "Handbook chat";
  browse.textContent = managing ? "Back to chat" : "Documents";
  document.title = managing ? "Documents | Knowledge Base" : "Knowledge Base | Engineering Handbook";
  document.querySelector("#manage-link").setAttribute("aria-current", managing ? "page" : "false");
  if (managing) {
    renderManager();
    document.querySelector("#manager-title").focus({ preventScroll: true });
  } else if (chatId) scrollToLatest();
}

function navigate(managing) {
  const path = managing ? "/documents" : "/";
  if (location.pathname !== path) window.history.pushState(null, "", path);
  displayPage();
  if (managing && !working && !uploading) loadLibrary();
}

function showNotice(text, error = false) {
  notice.hidden = !text;
  notice.classList.toggle("error", error);
  notice.textContent = text;
}

function chooseCollection(handbook) {
  handbookView = handbook;
  filter.value = "";
  if (!working && !uploading) showNotice("");
  renderManager();
}

function actionButton(entry, remove) {
  const label = remove ? "Delete" : "Re-index";
  const button = element("button", "quiet-button" + (remove ? " remove" : ""), label);
  button.type = "button";
  button.disabled = working || uploading || Boolean(request);
  button.setAttribute("aria-label", label + " " + entry.title);
  button.addEventListener("click", () => {
    pendingAction = { entry, remove };
    document.querySelector("#action-title").textContent = label + " document?";
    document.querySelector("#action-name").textContent = entry.title;
    document.querySelector("#action-description").textContent = remove
      ? "This removes the saved text and search vectors from this library. Existing chat messages will remain. To restore the document, upload the original file again."
      : "Gemini will create new embeddings from the saved text. This uses API quota. The existing index stays available until the update succeeds.";
    confirmAction.textContent = label;
    confirmAction.classList.toggle("danger", remove);
    actionDialog.showModal();
  });
  return button;
}

function fileRow(entry) {
  const row = element("article", "file-row");
  const ext = entry.id ? entry.title.split(".").pop().toLowerCase() : "md";
  const format = ext === "markdown" ? "md" : ext;
  const badge = element("span", "file-type " + format, format.toUpperCase());
  const info = element("div", "file-info");
  const title = documentButton(entry, false);
  const count = entry.sections.length;
  const details = [count + (count === 1 ? " passage" : " passages")];
  if (entry.size_bytes) details.unshift(entry.size_bytes < 1024 ? entry.size_bytes + " B"
    : (entry.size_bytes / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 }) + " KB");
  if (entry.ocr_pages?.length) details.push("OCR · " + entry.ocr_pages.length + " pg");
  if (entry.skipped_pages?.length) details.push(entry.skipped_pages.length + " skipped");
  info.append(title, element("p", "file-meta", details.join(" · ")));
  row.append(badge, info);
  if (entry.id) {
    const status = element("div", "file-status");
    status.append(element("span", "indexed", "Indexed"));
    if (entry.indexed_at) status.append(element("time", "", dateFormat.format(new Date(entry.indexed_at))));
    const actions = element("div", "file-actions");
    actions.append(actionButton(entry, false), actionButton(entry, true));
    row.append(status, actions);
  } else {
    row.append(element("span", "file-meta", "Read only"));
  }
  return row;
}

function renderManager() {
  const uploads = documents.filter(doc => doc.id);
  document.querySelector("#upload-count").textContent = uploads.length;
  viewUploads.setAttribute("aria-pressed", String(!handbookView));
  viewHandbook.setAttribute("aria-pressed", String(handbookView));
  const collection = handbookView ? documents.filter(doc => !doc.id) : uploads;
  const query = filter.value.trim().toLowerCase();
  const rows = collection.filter(entry => entry.title.toLowerCase().includes(query));
  fileList.replaceChildren(...rows.map(fileRow));
  fileList.hidden = !rows.length;
  const empty = document.querySelector("#empty-state");
  empty.hidden = Boolean(rows.length);
  if (rows.length) return;
  const waiting = loading && !documents.length;
  document.querySelector("#empty-title").textContent = waiting ? "Loading documents…"
    : libraryFailed ? "Library unavailable" : query ? "No matching documents"
    : handbookView ? "No handbook documents" : "No uploads yet";
  document.querySelector("#empty-hint").textContent = waiting ? ""
    : libraryFailed ? "Check that your local server is running." : query ? "Try another filename."
    : handbookView ? "" : "Upload a PDF, DOCX or Markdown file to ask questions about it.";
  emptyAction.hidden = waiting || (handbookView && !query && !libraryFailed);
  emptyAction.textContent = libraryFailed ? "Retry" : query ? "Clear search" : "Upload your first file";
  emptyAction.disabled = uploading || working || Boolean(request);
}

function removeUpload(entry) {
  documents = documents.filter(doc => doc.id !== entry.id);
  if (selectedDocument?.id === entry.id) selectDocument(null);
  for (const button of history.querySelectorAll(".citation")) {
    if (button.dataset.upload === entry.id) {
      button.replaceWith(element("span", "file-meta", "Source removed"));
    }
  }
  if (dialog.open) dialog.close();
}

async function applyAction(event) {
  event.preventDefault();
  if (!pendingAction || working) return;
  const { entry, remove } = pendingAction;
  pendingAction = null;
  actionDialog.close();
  working = true;
  libraryVersion++;
  updateSendButton();
  showNotice((remove ? "Deleting " : "Re-indexing ") + entry.title + "…");
  try {
    const response = await fetch("/api/documents/" + entry.id + (remove ? "" : "/reindex"), {
      method: remove ? "DELETE" : "POST",
      headers: { "X-KB-Action": remove ? "delete" : "reindex" },
    });
    const result = await response.json();
    if (!response.ok) {
      if (response.status === 404) await loadLibrary();
      throw new Error(result.error || "Could not update the library.");
    }
    if (remove) removeUpload(entry);
    else documents = documents.map(doc => doc.id === entry.id ? result.document : doc);
    renderLibrary();
    showNotice(entry.title + (remove ? " was deleted." : " was re-indexed."));
  } catch (error) {
    showNotice(error instanceof TypeError ? "Connection lost. Refresh to check the library." : error.message, true);
  } finally {
    working = false;
    updateSendButton();
  }
}

function renderLibrary() {
  libraryItems.replaceChildren(...documents.map((entry) => documentButton(entry, true)));
  renderManager();
}

async function loadLibrary() {
  const version = ++libraryVersion;
  try {
    const response = await fetch("/api/handbook");
    if (!response.ok) throw new Error("Handbook request failed.");
    const next = await response.json();
    if (version !== libraryVersion) return;
    for (const old of documents) {
      if (old.id && !next.some(doc => doc.id === old.id)) removeUpload(old);
    }
    documents = next;
    loading = libraryFailed = false;
    renderLibrary();
  } catch {
    if (version !== libraryVersion) return;
    loading = false;
    libraryFailed = true;
    showNotice("Could not refresh the library. Check your connection.", true);
    renderManager();
    libraryItems.replaceChildren(element("p", "library-status", "Documents are unavailable."));
  }
}

function selectDocument(entry) {
  selectedDocument = entry;
  scope.hidden = !entry;
  scopeLabel.textContent = entry ? entry.title : "";
  if (!uploading) uploadStatus.hidden = true;
  questionField.placeholder = entry ? "Ask about this document…" : "Ask a question about the handbook…";
  const empty = !history.childElementCount;
  welcome.hidden = !empty || Boolean(entry);
  preview.hidden = !entry || !empty;
  preview.replaceChildren();
  if (entry && empty) {
    const text = entry.sections[0]?.passage ?? "";
    const button = element("button", "quiet-button", "Read document");
    button.type = "button";
    button.addEventListener("click", () => openDocument(entry));
    preview.append(
      element("h2", "", entry.title),
      element("p", "", text.length > 300 ? text.slice(0, 300) + "…" : text),
      button,
    );
  }
  questionField.focus({ preventScroll: true });
}

function showUploadStatus(text, error = false) {
  if (!manager.hidden) {
    showNotice(text, error);
    return;
  }
  uploadStatus.hidden = false;
  uploadStatus.classList.toggle("error", error);
  uploadStatus.textContent = text;
}

async function uploadFile(file) {
  if (!file || uploading || working) return;
  uploadDialog.close();
  fileInput.value = "";
  if (!/\.(pdf|docx|md|markdown)$/i.test(file.name) || !file.size || file.size > 10 * 1024 * 1024) {
    showUploadStatus("Choose a non-empty PDF, DOCX or Markdown file up to 10 MB.", true);
    return;
  }
  uploading = true;
  updateSendButton();
  showUploadStatus(/\.pdf$/i.test(file.name)
    ? `Reading ${file.name}… Scanned pages use Thai and English OCR and may take longer.`
    : `Reading and indexing ${file.name}…`);
  try {
    const response = await fetch("/api/documents", {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-File-Name": encodeURIComponent(file.name),
      },
      body: file,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Upload failed. Please try again.");
    const entry = result.document;
    libraryVersion++;
    loading = libraryFailed = false;
    documents = [entry, ...documents.filter((doc) => doc.path !== entry.path)];
    if (!manager.hidden) chooseCollection(false);
    renderLibrary();
    if (manager.hidden) selectDocument(entry);
    const recognized = entry.ocr_pages?.length ?? 0;
    const skipped = entry.skipped_pages.length;
    const messages = [result.created ? "Ready to ask." : "Already in your library."];
    if (recognized) messages.push(`OCR read ${recognized} ${recognized === 1 ? "page" : "pages"}.`);
    if (skipped) messages.push(`No text found on ${entry.skipped_pages.slice(0, 4).join(", ")}${skipped > 4 ? " and " + (skipped - 4) + " more" : ""}.`);
    showUploadStatus(messages.join(" "));
  } catch (error) {
    showUploadStatus(error instanceof TypeError ? "Upload interrupted. Please retry." : error.message, true);
  } finally {
    uploading = false;
    updateSendButton();
  }
}

function showCitation(section) {
  const documentEntry = documents.find(({ path }) => path === section.source.split("#")[0]);
  const label = documentEntry?.title ?? "Handbook source";
  openDialog(label, section.heading, sourceSection(section, false));
}

function appendMessage(role, text, sourceTitle = selectedDocument?.title) {
  const message = element("article", `message ${role}`);
  const author = sourceTitle ? `You · ${sourceTitle}` : "You";
  const label = element("p", "message-label", role === "user" ? author : "Knowledge Base");
  const bubble = element("div", "bubble");
  const content = element("p", "message-text", text);
  bubble.append(content);
  message.append(label, bubble);
  history.append(message);
  return { message, bubble, content };
}

function renderCitations(bubble, citations) {
  if (!citations.length) return;
  const group = element("div", "citation-group");
  const list = element("ul", "citation-list");
  for (const section of citations) {
    const item = element("li");
    if (section.unavailable) {
      item.append(element("span", "file-meta", "Source removed or changed"));
      list.append(item);
      continue;
    }
    const sourceDocument = documents.find(({ path }) => path === section.source.split("#")[0]);
    const title = sourceDocument && section.source.startsWith("uploads/")
      ? `${sourceDocument.title} · ${section.heading}` : section.heading;
    const button = element("button", "citation", title);
    if (sourceDocument?.id) button.dataset.upload = sourceDocument.id;
    button.type = "button";
    button.addEventListener("click", () => showCitation(section));
    item.append(button);
    list.append(item);
  }
  group.append(element("h3", "", citations.length === 1 ? "Source" : "Sources"), list);
  bubble.append(group);
}

function updateSendButton() {
  const busy = Boolean(request) || uploading || openingChat;
  sendButton.disabled = busy || !questionField.value.trim();
  uploadButton.disabled = busy || working;
  if (!manager.hidden) renderManager();
  searchMode.disabled = Boolean(request) || openingChat;
  questionField.disabled = openingChat;
  sendButton.textContent = request ? "Sending…" : "Send";
  for (const button of document.querySelectorAll("[data-reset], [data-history], .chat-link, .remove-chat")) {
    button.disabled = busy;
  }
}

function scrollToLatest() {
  scrollArea.scrollTop = scrollArea.scrollHeight;
}

async function ask(question) {
  if (request || uploading || openingChat || !question) return;
  const activeRequest = new AbortController();
  const mode = searchMode.value;
  request = activeRequest;
  welcome.hidden = true;
  preview.hidden = true;
  uploadStatus.hidden = true;
  questionField.value = "";
  updateSendButton();
  appendMessage("user", question);
  const { message, bubble, content } = appendMessage("pending", "Searching the handbook…");
  scrollToLatest();

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, search_mode: mode, document_path: selectedDocument?.path,
        chat_id: chatId, previous_turn: previousTurn }),
      signal: activeRequest.signal,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "The question could not be answered.");
    setActiveChat(data.chat_id, data.turn_id);
    refreshChats();
    content.textContent = "";
    renderText(content, data.answer);
    renderCitations(bubble, data.citations);
  } catch (error) {
    if (activeRequest.signal.aborted) return;
    message.classList.add("error");
    content.textContent = error instanceof TypeError ? "The local server is unreachable. Try again when it is running." : error.message;
    if (!questionField.value) questionField.value = question;
  } finally {
    if (request === activeRequest) {
      request = null;
      message.classList.remove("pending");
      updateSendButton();
      scrollToLatest();
    }
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  ask(questionField.value.trim());
});
questionField.addEventListener("input", updateSendButton);
questionField.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  if (!sendButton.disabled) form.requestSubmit();
});
for (const button of document.querySelectorAll("[data-question]")) {
  button.addEventListener("click", () => {
    questionField.focus({ preventScroll: true });
    ask(button.dataset.question);
  });
}
for (const button of document.querySelectorAll("[data-reset]")) {
  button.addEventListener("click", newChat);
}
for (const button of document.querySelectorAll("[data-history]")) {
  button.addEventListener("click", () => {
    chatFilter.value = "";
    chatDialog.showModal();
    renderChats();
    refreshChats();
  });
}
chatFilter.addEventListener("input", renderChats);
document.querySelector("#delete-chat-form").addEventListener("submit", deleteChat);
document.querySelector("#keep-chat").addEventListener("click", () => deleteChatDialog.close());
browse.addEventListener("click", () => navigate(manager.hidden));
document.querySelector("#manage-link").addEventListener("click", event => {
  event.preventDefault();
  navigate(true);
});
window.addEventListener("popstate", () => {
  displayPage();
  if (!manager.hidden && !working && !uploading) loadLibrary();
});
viewUploads.addEventListener("click", () => chooseCollection(false));
viewHandbook.addEventListener("click", () => chooseCollection(true));
filter.addEventListener("input", renderManager);
emptyAction.addEventListener("click", () => {
  if (libraryFailed) {
    showNotice("");
    loadLibrary();
  } else if (filter.value.trim()) {
    filter.value = "";
    renderManager();
    filter.focus();
  } else uploadDialog.showModal();
});
document.querySelector("#action-form").addEventListener("submit", applyAction);
document.querySelector("#cancel-action").addEventListener("click", () => actionDialog.close());
actionDialog.addEventListener("close", () => { pendingAction = null; });
document.querySelector("#clear-scope").addEventListener("click", () => selectDocument(null));
uploadButton.addEventListener("click", () => uploadDialog.showModal());
document.querySelector("#choose-file").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => uploadFile(fileInput.files[0]));
dropZone.addEventListener("dragover", (event) => {
  event.preventDefault();
  dropZone.classList.add("dragging");
});
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragging"));
dropZone.addEventListener("drop", (event) => {
  event.preventDefault();
  dropZone.classList.remove("dragging");
  if (event.dataTransfer.files.length !== 1) {
    uploadDialog.close();
    showUploadStatus("Drop one file at a time.", true);
    return;
  }
  uploadFile(event.dataTransfer.files[0]);
});
displayPage();
const savedId = sessionStorage.getItem(activeKey);
openingChat = Boolean(savedId);
updateSendButton();
Promise.all([loadLibrary(), refreshChats()]).then(() => {
  if (savedId) openChat(savedId, true);
});
