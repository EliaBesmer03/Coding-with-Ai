/* @trace -> REQ-2, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9, CON-2, NFR-1, NFR-2, UC-2, UC-4, UC-5, UC-6, UC-7 */
(function () {
  'use strict';

  var USER_COOKIE = 'user_id';
  var STORAGE_KEY = 'group_chat_user_id';

  function readCookie(name) {
    var prefix = name + '=';
    var parts = document.cookie ? document.cookie.split(';') : [];
    for (var i = 0; i < parts.length; i += 1) {
      var part = parts[i].trim();
      if (part.indexOf(prefix) === 0) {
        return decodeURIComponent(part.slice(prefix.length));
      }
    }
    return '';
  }

  function writeCookie(name, value, days) {
    var maxAge = days * 24 * 60 * 60;
    document.cookie = name + '=' + encodeURIComponent(value) + '; Max-Age=' + maxAge + '; Path=/; SameSite=Lax';
  }

  function syncSessionPointer() {
    var cookieValue = readCookie(USER_COOKIE);
    var storedValue = '';
    try {
      storedValue = window.localStorage.getItem(STORAGE_KEY) || '';
    } catch (error) {
      storedValue = '';
    }
    if (cookieValue && !storedValue) {
      try { window.localStorage.setItem(STORAGE_KEY, cookieValue); } catch (error) {}
    } else if (!cookieValue && storedValue) {
      writeCookie(USER_COOKIE, storedValue, 365);
    }
    var status = document.getElementById('resume-status');
    if (status) {
      status.textContent = cookieValue || storedValue ? 'Resuming your saved session...' : '';
    }
  }

  function findMessage(container, messageId) {
    var items = container.querySelectorAll('[data-message-id]');
    for (var i = 0; i < items.length; i += 1) {
      if (items[i].getAttribute('data-message-id') === String(messageId)) {
        return items[i];
      }
    }
    return null;
  }

  function removeEmptyState() {
    var empty = document.getElementById('empty-conversation');
    if (empty) {
      empty.remove();
    }
  }

  function createMessageElement(payload) {
    var article = document.createElement('article');
    article.className = 'message';
    article.id = 'message-' + String(payload.id);
    article.setAttribute('data-message-id', String(payload.id));
    article.setAttribute('data-original-text', payload.original_text || '');

    var meta = document.createElement('div');
    meta.className = 'meta';
    var sender = document.createElement('strong');
    sender.textContent = payload.sender_name || '';
    var time = document.createElement('time');
    if (payload.created_at) {
      time.dateTime = payload.created_at;
    }
    time.textContent = payload.created_at || '';
    meta.appendChild(sender);
    meta.appendChild(time);

    var text = document.createElement('p');
    text.className = 'text';
    text.textContent = payload.text || payload.original_text || '';

    article.appendChild(meta);
    article.appendChild(text);
    return article;
  }

  function upsertMessage(payload) {
    var container = document.getElementById('messages');
    if (!container || !payload || payload.id === undefined || payload.id === null) {
      return;
    }
    removeEmptyState();
    var article = findMessage(container, payload.id);
    if (!article) {
      container.appendChild(createMessageElement(payload));
      container.scrollTop = container.scrollHeight;
      return;
    }
    var text = article.querySelector('.text');
    if (text) {
      text.textContent = payload.text || payload.original_text || '';
    }
    var time = article.querySelector('time');
    if (time && payload.created_at) {
      time.dateTime = payload.created_at;
      time.textContent = payload.created_at;
    }
  }

  function setupLiveUpdates() {
    var container = document.getElementById('messages');
    if (!container || typeof EventSource === 'undefined') {
      return;
    }
    var groupId = container.getAttribute('data-group-id');
    if (!groupId) {
      return;
    }
    var source = new EventSource('/groups/' + encodeURIComponent(groupId) + '/events');
    source.addEventListener('message', function (event) {
      try { upsertMessage(JSON.parse(event.data)); } catch (error) {}
    });
    source.addEventListener('translation', function (event) {
      try { upsertMessage(JSON.parse(event.data)); } catch (error) {}
    });
    source.onerror = function () {
      return undefined;
    };
    window.addEventListener('beforeunload', function () {
      source.close();
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    syncSessionPointer();
    setupLiveUpdates();
  });
})();
