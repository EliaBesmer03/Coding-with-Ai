'use strict';

// @trace -> UC-1, UC-2, UC-3, UC-4, UC-5, REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1, CON-1, CON-2

const API_PATHS = {
  signUp: ['/sign-up', '/signup', '/api/sign-up', '/api/signup'],
  listGroups: ['/groups', '/api/groups'],
  createGroup: ['/groups', '/api/groups'],
  joinGroup: (id) => [`/groups/${encodeURIComponent(id)}/join`, `/api/groups/${encodeURIComponent(id)}/join`],
  openGroup: (id) => [
    `/groups/${encodeURIComponent(id)}/messages`,
    `/groups/${encodeURIComponent(id)}/history`,
    `/groups/${encodeURIComponent(id)}/open`,
    `/groups/${encodeURIComponent(id)}`,
    `/api/groups/${encodeURIComponent(id)}/messages`,
  ],
  sendMessage: (id) => [
    `/groups/${encodeURIComponent(id)}/messages`,
    `/groups/${encodeURIComponent(id)}/send`,
    `/api/groups/${encodeURIComponent(id)}/messages`,
  ],
  streamMessages: (id) => [
    `/groups/${encodeURIComponent(id)}/stream`,
    `/groups/${encodeURIComponent(id)}/events`,
    `/groups/${encodeURIComponent(id)}/subscribe`,
    `/api/groups/${encodeURIComponent(id)}/stream`,
  ],
};

const STREAM_OPEN_TIMEOUT_MS = 2500;

const state = {
  currentGroupId: null,
  currentUser: null,
  groups: [],
  messages: new Map(),
  streamSource: null,
  streamGroupId: null,
};

const els = {};

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initialize);
} else {
  initialize();
}

function initialize() {
  cacheElements();
  initLanguageSelection();
  bindEvents();
  bootstrap();
}

function cacheElements() {
  els.authPanel = document.getElementById('auth-panel');
  els.chatPanel = document.getElementById('chat-panel');
  els.currentUser = document.getElementById('current-user');
  els.signupForm = document.getElementById('signup-form');
  els.signupName = document.getElementById('signup-name');
  els.signupLanguage = document.getElementById('signup-language');
  els.signupButton = document.getElementById('signup-button');
  els.authStatus = document.getElementById('auth-status');
  els.createGroupForm = document.getElementById('create-group-form');
  els.createGroupButton = document.getElementById('create-group-button');
  els.joinGroupForm = document.getElementById('join-group-form');
  els.joinGroupId = document.getElementById('join-group-id');
  els.joinGroupButton = document.getElementById('join-group-button');
  els.groupList = document.getElementById('group-list');
  els.groupStatus = document.getElementById('group-status');
  els.currentGroupTitle = document.getElementById('current-group-title');
  els.liveStatus = document.getElementById('live-status');
  els.messageList = document.getElementById('message-list');
  els.emptyState = document.getElementById('empty-state');
  els.messageForm = document.getElementById('message-form');
  els.messageInput = document.getElementById('message-input');
  els.sendButton = document.getElementById('send-button');
  els.messageStatus = document.getElementById('message-status');
}

function bindEvents() {
  els.signupForm.addEventListener('submit', handleSignUp);
  els.createGroupForm.addEventListener('submit', handleCreateGroup);
  els.joinGroupForm.addEventListener('submit', handleJoinGroup);
  els.messageForm.addEventListener('submit', handleSendMessage);
  els.messageInput.addEventListener('input', updateSendButton);
  els.groupList.addEventListener('click', handleGroupListClick);
}

function initLanguageSelection() {
  const browserLanguage = (navigator.language || 'en').split('-')[0].toLowerCase();
  const options = Array.from(els.signupLanguage.options).map((option) => option.value);
  if (options.indexOf(browserLanguage) !== -1) {
    els.signupLanguage.value = browserLanguage;
  }
}

async function bootstrap() {
  try {
    await fetchGroups();
    updateCurrentUser();
    showChat();
  } catch (error) {
    showAuth();
    if (error.status && error.status !== 401 && error.status !== 403) {
      setAuthStatus(error.message || 'Could not reach the chat server.');
    }
  }
}

async function handleSignUp(event) {
  event.preventDefault();
  const name = els.signupName.value.trim();
  const language = els.signupLanguage.value;
  if (!name) {
    setAuthStatus('Enter a name.');
    els.signupName.focus();
    return;
  }

  els.signupButton.disabled = true;
  setAuthStatus('Signing up...');

  try {
    const data = await requestJson(API_PATHS.signUp, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ name, language }),
    });
    state.currentUser = extractUser(data);
    updateCurrentUser();
    setAuthStatus('');
    showChat();
    await fetchGroups();
  } catch (error) {
    if (error.status === 409 || /already|taken|duplicate|exists/i.test(error.message || '')) {
      setAuthStatus('That name is already taken. Choose another.');
    } else {
      setAuthStatus(error.message || 'Could not sign up.');
    }
  } finally {
    els.signupButton.disabled = false;
  }
}

async function handleCreateGroup(event) {
  event.preventDefault();
  els.createGroupButton.disabled = true;
  setGroupStatus('Creating group...');

  try {
    const data = await requestJson(API_PATHS.createGroup, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({}),
    });
    await fetchGroups();
    const groupId = extractGroupId(data);
    setGroupStatus('');
    if (groupId !== null && groupId !== undefined && groupId !== '') {
      await openGroup(String(groupId));
    }
  } catch (error) {
    setGroupStatus(error.message || 'Could not create group.');
  } finally {
    els.createGroupButton.disabled = false;
  }
}

async function handleJoinGroup(event) {
  event.preventDefault();
  const groupId = els.joinGroupId.value.trim();
  if (!groupId) {
    setGroupStatus('Enter a group ID.');
    els.joinGroupId.focus();
    return;
  }

  els.joinGroupButton.disabled = true;
  setGroupStatus('Joining group...');

  try {
    await requestJson(API_PATHS.joinGroup(groupId), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({}),
    });
    els.joinGroupId.value = '';
    await fetchGroups();
    setGroupStatus('');
    await openGroup(groupId);
  } catch (error) {
    setGroupStatus(error.message || 'Could not join group.');
  } finally {
    els.joinGroupButton.disabled = false;
  }
}

function handleGroupListClick(event) {
  const button = event.target.closest('button[data-group-id]');
  if (!button) return;
  const groupId = button.getAttribute('data-group-id');
  if (groupId) openGroup(groupId);
}

async function handleSendMessage(event) {
  event.preventDefault();
  const groupId = state.currentGroupId;
  const text = els.messageInput.value.trim();
  if (!groupId || !text) return;

  els.sendButton.disabled = true;
  setMessageStatus('Sending...');

  try {
    const data = await requestJson(API_PATHS.sendMessage(groupId), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ text }),
    });
    els.messageInput.value = '';
    setMessageStatus('');
    const presentation = extractSentPresentation(data);
    if (presentation) {
      mergePresentation(presentation, true);
      renderMessages();
    }
    els.messageInput.focus();
  } catch (error) {
    setMessageStatus(error.message || 'Could not send message.');
  } finally {
    updateSendButton();
  }
}

async function fetchGroups() {
  const data = await requestJson(API_PATHS.listGroups, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  const groups = extractGroups(data);
  state.groups = groups;
  renderGroups(groups);
  return groups;
}

async function openGroup(groupId) {
  if (groupId === null || groupId === undefined || groupId === '') return;
  const id = String(groupId);

  closeStream();
  state.currentGroupId = id;
  state.messages.clear();
  renderMessages();
  updateConversationForGroup(id);
  setMessageStatus('');
  setLiveStatus('connecting', 'Connecting...');

  const subscribed = await connectStream(id);
  if (state.currentGroupId !== id) return;
  if (!subscribed) setLiveStatus('offline', 'Live updates offline');
  await refreshHistory(id);
}

function updateConversationForGroup(groupId) {
  const group = state.groups.find((candidate) => String(extractGroupId(candidate)) === String(groupId));
  els.currentGroupTitle.textContent = group ? groupTitle(group) : `Group ${groupId}`;
  els.messageInput.disabled = false;
  els.sendButton.disabled = true;
  els.emptyState.hidden = false;
  els.emptyState.textContent = 'No messages yet.';
  renderGroups(state.groups);
  els.messageInput.focus();
}

async function connectStream(groupId) {
  if (typeof window.EventSource !== 'function') {
    setLiveStatus('offline', 'Live updates unsupported');
    return false;
  }

  const candidates = API_PATHS.streamMessages(groupId);
  for (const url of candidates) {
    if (state.currentGroupId !== groupId) return false;
    const opened = await tryStreamUrl(url, groupId);
    if (opened) return true;
  }
  return false;
}

function tryStreamUrl(url, groupId) {
  return new Promise((resolve) => {
    let settled = false;
    let hasOpened = false;
    let source = null;
    let timer = null;

    const finish = (value) => {
      if (settled) return;
      settled = true;
      if (timer !== null) window.clearTimeout(timer);
      resolve(value);
    };

    timer = window.setTimeout(() => {
      if (!hasOpened) {
        if (source) source.close();
        finish(false);
      }
    }, STREAM_OPEN_TIMEOUT_MS);

    try {
      source = new EventSource(url, { withCredentials: true });
    } catch (error) {
      finish(false);
      return;
    }

    source.onopen = () => {
      if (state.currentGroupId !== groupId) {
        source.close();
        finish(false);
        return;
      }

      setLiveStatus('live', 'Live');

      if (!hasOpened) {
        hasOpened = true;
        state.streamSource = source;
        state.streamGroupId = groupId;
        finish(true);
        return;
      }

      refreshHistory(groupId);
    };

    source.onerror = () => {
      if (state.currentGroupId !== groupId) {
        source.close();
        finish(false);
        return;
      }

      if (!hasOpened) {
        source.close();
        finish(false);
        return;
      }

      setLiveStatus('reconnecting', 'Reconnecting...');
    };

    source.addEventListener('initial', (event) => {
      if (state.currentGroupId !== groupId) return;
      handleStreamEvent(event, 'initial');
    });

    source.addEventListener('final', (event) => {
      if (state.currentGroupId !== groupId) return;
      handleStreamEvent(event, 'final');
    });

    source.addEventListener('message', (event) => {
      if (state.currentGroupId !== groupId) return;
      handleStreamEvent(event, 'message');
    });

    source.addEventListener('ready', () => {
      if (state.currentGroupId === groupId) setLiveStatus('live', 'Live');
    });
  });
}

function closeStream() {
  if (state.streamSource) {
    try {
      state.streamSource.close();
    } catch (error) {
      // The browser may already have closed the stream.
    }
    state.streamSource = null;
  }
  state.streamGroupId = null;
  setLiveStatus('offline', 'Live updates offline');
}

function handleStreamEvent(event, eventType) {
  let raw = null;
  try {
    raw = JSON.parse(event.data);
  } catch (error) {
    return;
  }

  const presentation = normalizePresentation(raw, {
    defaultFinal: eventType !== 'initial',
    eventType,
  });

  if (!presentation) return;

  const isFinal = eventType === 'final' || presentation._final;
  mergePresentation(presentation, isFinal);
  renderMessages();
}

async function refreshHistory(groupId) {
  const id = String(groupId);
  try {
    const data = await requestJson(API_PATHS.openGroup(id), {
      method: 'GET',
      headers: { Accept: 'application/json' },
    });
    if (state.currentGroupId !== id) return;

    const items = extractMessages(data);
    for (const item of items) {
      const presentation = normalizePresentation(item, {
        defaultFinal: true,
        eventType: 'history',
        forceFinal: true,
      });
      if (presentation) mergePresentation(presentation, true);
    }
    renderMessages();
  } catch (error) {
    if (state.currentGroupId === id) {
      setMessageStatus(error.message || 'Could not load message history.');
    }
  }
}

function extractSentPresentation(data) {
  const candidates = [
    data,
    data && data.message,
    data && data.displayed_message,
    data && data.displayedMessage,
    data && data.presentation,
  ];

  for (const candidate of candidates) {
    if (!isObject(candidate)) continue;
    const presentation = normalizePresentation(candidate, {
      defaultFinal: true,
      eventType: 'message',
    });
    if (presentation && presentation.text !== '') return presentation;
  }
  return null;
}

function normalizePresentation(raw, options) {
  if (!isObject(raw)) return null;

  const envelope = raw;
  const message = isObject(envelope.message) ? envelope.message : {};
  const directPresentation = [
    envelope.displayed_message,
    envelope.displayedMessage,
    envelope.displayed,
    envelope.presentation,
  ].find(isObject) || {};

  const sources = [directPresentation, message, envelope];
  const pick = (...keys) => {
    for (const source of sources) {
      if (!source) continue;
      for (const key of keys) {
        if (source[key] !== undefined && source[key] !== null) return source[key];
      }
    }
    return undefined;
  };

  const messageId = pick('message_id', 'messageId', 'id', 'uuid');
  if (messageId === undefined || messageId === null) return null;

  const text = pick('text', 'translated_text', 'translatedText', 'content', 'body');
  const language = pick('language', 'target_language', 'targetLanguage', 'reader_language', 'readerLanguage');
  const sourceLanguage = pick('source_language', 'sourceLanguage', 'original_language', 'originalLanguage');
  const note = pick('note', 'translation_note', 'translationNote');
  const createdAt = pick('created_at', 'createdAt', 'timestamp', 'sent_at', 'sentAt');
  const sender = pick('sender_name', 'senderName', 'user_name', 'userName', 'name', 'user_id', 'userId');

  let isFinal = options && options.defaultFinal !== false;
  if (options && options.eventType === 'initial') isFinal = false;
  if (options && options.eventType === 'final') isFinal = true;

  const finalFlag = pick('final', 'is_final', 'isFinal');
  if (typeof finalFlag === 'boolean') isFinal = finalFlag;

  const provisionalFlag = pick('provisional', 'is_provisional', 'isProvisional');
  if (typeof provisionalFlag === 'boolean') isFinal = !provisionalFlag;

  const status = pick('status', 'presentation_status', 'presentationStatus');
  if (typeof status === 'string') {
    const normalizedStatus = status.toLowerCase();
    if (normalizedStatus === 'initial' || normalizedStatus === 'provisional') isFinal = false;
    if (normalizedStatus === 'final') isFinal = true;
  }

  if (options && options.forceFinal) isFinal = true;

  return {
    message_id: String(messageId),
    text: text === undefined || text === null ? '' : String(text),
    language: language === undefined || language === null ? '' : String(language),
    source_language: sourceLanguage === undefined || sourceLanguage === null ? '' : String(sourceLanguage),
    note: note === undefined || note === null ? '' : String(note),
    created_at: createdAt,
    sender: sender === undefined || sender === null ? '' : String(sender),
    _final: isFinal,
  };
}

function mergePresentation(incoming, isFinal) {
  if (!incoming || incoming.message_id === undefined || incoming.message_id === null) return;

  const existing = state.messages.get(incoming.message_id);
  const final = Boolean(isFinal || incoming._final);

  if (existing && existing._final && !final) return;

  const merged = Object.assign({}, existing || {}, incoming);
  if (
    existing &&
    existing.created_at !== undefined &&
    (incoming.created_at === undefined || incoming.created_at === null || incoming.created_at === '')
  ) {
    merged.created_at = existing.created_at;
  }

  merged._final = final;
  state.messages.set(incoming.message_id, merged);
}

function renderMessages() {
  const messages = Array.from(state.messages.values()).sort(comparePresentations);
  els.messageList.replaceChildren(...messages.map(createMessageElement));

  if (!state.currentGroupId) {
    els.emptyState.hidden = false;
    els.emptyState.textContent = 'Choose a group or create one to begin.';
  } else if (messages.length === 0) {
    els.emptyState.hidden = false;
    els.emptyState.textContent = 'No messages yet.';
  } else {
    els.emptyState.hidden = true;
  }
}

function createMessageElement(presentation) {
  const item = document.createElement('li');
  item.className = presentation._final ? 'message final' : 'message provisional';
  item.dataset.messageId = presentation.message_id;

  const meta = document.createElement('div');
  meta.className = 'message-meta';

  const sender = document.createElement('span');
  sender.className = 'message-sender';
  sender.textContent = presentation.sender || 'Member';
  meta.append(sender);

  if (presentation.language) {
    const language = document.createElement('span');
    language.className = 'message-language';
    language.textContent = presentation.language;
    meta.append(language);
  }

  const time = document.createElement('span');
  time.className = 'message-time';
  time.textContent = formatTime(presentation.created_at);
  meta.append(time);

  const text = document.createElement('p');
  text.className = 'message-text';
  text.textContent = presentation.text;

  item.append(meta, text);

  if (presentation.note) {
    const note = document.createElement('span');
    note.className = 'message-note';
    note.textContent = presentation.note;
    item.append(note);
  }

  return item;
}

function comparePresentations(left, right) {
  const leftTime = timeValue(left.created_at);
  const rightTime = timeValue(right.created_at);
  if (leftTime !== rightTime) return leftTime - rightTime;

  const leftId = numericValue(left.message_id);
  const rightId = numericValue(right.message_id);
  if (!Number.isNaN(leftId) && !Number.isNaN(rightId) && leftId !== rightId) return leftId - rightId;

  return String(left.message_id).localeCompare(String(right.message_id));
}

function timeValue(value) {
  if (value === undefined || value === null || value === '') return 0;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? 0 : parsed;
}

function numericValue(value) {
  const parsed = Number(value);
  return Number.isNaN(parsed) ? NaN : parsed;
}

function formatTime(value) {
  if (value === undefined || value === null || value === '') return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function extractGroups(data) {
  if (Array.isArray(data)) return data;
  if (!isObject(data)) return [];
  for (const key of ['groups', 'items', 'data']) {
    if (Array.isArray(data[key])) return data[key];
  }
  return [];
}

function extractMessages(data) {
  if (Array.isArray(data)) return data;
  if (!isObject(data)) return [];
  for (const key of ['messages', 'history', 'displayed_messages', 'displayedMessages', 'items', 'data']) {
    if (Array.isArray(data[key])) return data[key];
  }
  return [];
}

function extractGroupId(value) {
  if (value === null || value === undefined) return null;
  if (isObject(value.group)) return extractGroupId(value.group);
  if (value.group_id !== undefined) return value.group_id;
  if (value.groupId !== undefined) return value.groupId;
  if (value.id !== undefined) return value.id;
  if (value.uuid !== undefined) return value.uuid;
  return null;
}

function extractUser(data) {
  if (!isObject(data)) return null;
  if (isObject(data.user)) return data.user;
  return data;
}

function groupTitle(group) {
  if (!isObject(group)) return 'Group';
  const id = extractGroupId(group);
  if (group.name) return String(group.name);
  if (group.title) return String(group.title);
  if (id !== null && id !== undefined) return `Group ${id}`;
  return 'Group';
}

function renderGroups(groups) {
  els.groupList.replaceChildren();

  if (!groups.length) {
    const item = document.createElement('li');
    item.className = 'empty-group';
    item.textContent = 'No groups yet.';
    els.groupList.append(item);
    return;
  }

  for (const group of groups) {
    const groupId = extractGroupId(group);
    if (groupId === null || groupId === undefined) continue;

    const item = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'group-button';
    button.setAttribute('data-group-id', String(groupId));
    button.textContent = groupTitle(group);
    if (state.currentGroupId === String(groupId)) button.classList.add('active');
    item.append(button);
    els.groupList.append(item);
  }
}

function updateSendButton() {
  els.sendButton.disabled = !state.currentGroupId || els.messageInput.value.trim() === '';
}

function showAuth() {
  els.authPanel.hidden = false;
  els.chatPanel.hidden = true;
}

function showChat() {
  els.authPanel.hidden = true;
  els.chatPanel.hidden = false;
}

function updateCurrentUser() {
  const user = state.currentUser;
  els.currentUser.hidden = false;
  if (user) {
    const name = user.name || user.user_name || user.userName;
    els.currentUser.textContent = name ? `Signed in as ${name}` : 'Signed in';
  } else {
    els.currentUser.textContent = 'Signed in';
  }
}

function setAuthStatus(message) {
  els.authStatus.textContent = message;
}

function setGroupStatus(message) {
  els.groupStatus.textContent = message;
}

function setMessageStatus(message) {
  els.messageStatus.textContent = message;
}

function setLiveStatus(status, label) {
  els.liveStatus.dataset.state = status;
  els.liveStatus.textContent = label;
}

async function requestJson(paths, options) {
  const response = await request(paths, options);
  let body = null;

  if (response.status !== 204 && response.status !== 205) {
    const contentType = response.headers.get('content-type') || '';
    try {
      body = contentType.indexOf('application/json') !== -1 ? await response.json() : await response.text();
    } catch (error) {
      body = null;
    }
  }

  if (!response.ok) {
    let detail = body;
    if (isObject(body)) detail = body.detail ?? body.message ?? body.error;
    if (Array.isArray(detail)) {
      detail = detail.map((item) => (isObject(item) ? (item.msg || item.message || JSON.stringify(item)) : String(item))).join('; ');
    }
    const message = detail ? String(detail) : `${response.status} ${response.statusText}`;
    const error = new Error(message);
    error.status = response.status;
    error.body = body;
    throw error;
  }

  return body;
}

async function request(paths, options) {
  const list = Array.isArray(paths) ? paths : [paths];
  let lastResponse = null;
  let lastError = null;

  for (const path of list) {
    try {
      const response = await fetch(path, buildFetchOptions(options || {}));
      if (response.status === 404 || response.status === 405) {
        lastResponse = response;
        continue;
      }
      return response;
    } catch (error) {
      lastError = error;
    }
  }

  if (lastResponse) return lastResponse;
  throw lastError || new Error('Network request failed.');
}

function buildFetchOptions(options) {
  const opts = Object.assign({}, options);
  opts.credentials = 'same-origin';

  const headers = Object.assign({}, options.headers || {});
  if (opts.body !== undefined && opts.body !== null && !headers['Content-Type'] && !headers['content-type']) {
    headers['Content-Type'] = 'application/json';
  }

  const method = (opts.method || 'GET').toUpperCase();
  if (method !== 'GET' && method !== 'HEAD') {
    const csrf = getCookie('csrf_token') || getCookie('csrftoken') || getCookie('XSRF-TOKEN');
    if (csrf) {
      headers['X-CSRF-Token'] = csrf;
      headers['X-CSRFToken'] = csrf;
    }
  }

  opts.headers = headers;
  return opts;
}

function getCookie(name) {
  const prefix = encodeURIComponent(name) + '=';
  const parts = document.cookie ? document.cookie.split('; ') : [];
  for (const part of parts) {
    if (part.indexOf(prefix) === 0) return decodeURIComponent(part.slice(prefix.length));
  }
  return '';
}

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}