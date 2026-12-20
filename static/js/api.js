/* =====================================================================
   전기 설비 관리 시스템 v1.2 — api.js
   서버 통신(api) · 전체 자료 새로고침(refreshAll / refreshSettings /
   refreshCategories) · 서버 정보/LAN 배지
   ===================================================================== */
(function (EFM) {
  'use strict';

  var state = EFM.state;
  var $ = EFM.$;

  /* ---------------- API 호출 공통 ---------------- */
  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || 'GET', cache: 'no-store', headers: {} };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    if (state.editToken) init.headers['X-Edit-Token'] = state.editToken;
    return fetch(path, init).then(function (res) {
      return res.text().then(function (txt) {
        var data = null;
        try { data = txt ? JSON.parse(txt) : null; } catch (e) { data = null; }
        if (!res.ok) {
          var err = new Error((data && data.error) || ('요청 실패 (' + res.status + ')'));
          err.status = res.status; err.data = data;
          if (res.status === 401 && data && data.edit_lock_enabled) {
            EFM.clearEditToken();
            state.editLockEnabled = true; state.editUnlocked = false;
            EFM.renderLockBadge();
            EFM.handleEditLocked();
          }
          throw err;
        }
        return data;
      });
    }, function () {
      throw new Error('서버에 연결할 수 없습니다. 서버 창이 열려 있는지 확인하세요.');
    });
  }

  /* ---------------- 데이터 로드 ---------------- */
  function refreshAll(silent) {
    return Promise.all([
      api('/api/dashboard'), api('/api/equipment'), api('/api/parts'), api('/api/logs'),
      api('/api/settings'), api('/api/categories'), api('/api/fields')
    ]).then(function (arr) {
      state.dashboard = arr[0];
      state.equipment = arr[1];
      state.parts = arr[2];
      state.logs = arr[3];
      state.settings = arr[4];
      if (arr[5] && arr[5].categories) {
        state.categoryInfo = arr[5];
        state.categories = arr[5].categories.slice();
      }
      if (arr[6] && arr[6].builtin_fields) {
        state.fields = arr[6];
      }
      EFM.syncLockFlagsFromSettings(arr[4]);
      if (!state.expandedInit && state.equipment.length) {
        var parents = new Set();
        state.equipment.forEach(function (e) { if (e.parent_id != null) parents.add(e.parent_id); });
        parents.forEach(function (id) { state.expanded.add(id); });
        state.expandedInit = true;
      }
      if (state.selectedId != null && !state.equipment.some(function (e) { return e.id === state.selectedId; })) {
        state.selectedId = null; state.detailOpen = false;
      }
      EFM.renderAll();
    }).catch(function (e) {
      if (!silent) EFM.toast(e.message, 'err');
    });
  }

  function refreshSettings() {
    return api('/api/settings').then(function (s) {
      state.settings = s;
      EFM.syncLockFlagsFromSettings(s);
      EFM.renderBackupBadge();
      EFM.renderLockBadge();
      return s;
    }).catch(function () {});
  }

  function refreshCategories() {
    return api('/api/categories').then(function (info) {
      state.categoryInfo = info;
      if (info && info.categories) state.categories = info.categories.slice();
      return info;
    });
  }

  function refreshFields() {
    return api('/api/fields').then(function (info) {
      if (info && info.builtin_fields) state.fields = info;
      return info;
    });
  }

  /* ---------------- 서버 정보 / LAN 배지 ---------------- */
  function renderServerInfo() {
    var si = state.serverInfo;
    var el = $('#lanBadge');
    el.classList.remove('lan-only-local');
    if (!si) { $('#lanUrl').textContent = location.host; return; }
    $('#lanUrl').textContent = String(si.primary_url || si.local_url).replace(/^https?:\/\//, '');
    el.title = '동료 PC 접속 주소 (클릭하면 복사)\n' + ((si.urls && si.urls.length) ? si.urls.join('\n') : si.local_url);
    if (!si.lan_available) el.classList.add('lan-only-local');
  }
  function refreshServerInfo() {
    api('/api/server-info').then(function (si) { state.serverInfo = si; renderServerInfo(); }).catch(function () {});
  }

  EFM.api = api;
  EFM.refreshAll = refreshAll;
  EFM.refreshSettings = refreshSettings;
  EFM.refreshCategories = refreshCategories;
  EFM.refreshFields = refreshFields;
  EFM.renderServerInfo = renderServerInfo;
  EFM.refreshServerInfo = refreshServerInfo;
})(window.EFM);
