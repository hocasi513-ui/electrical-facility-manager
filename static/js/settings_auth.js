/* =====================================================================
   전기 설비 관리 시스템 v1.2 — settings_auth.js
   자동 보조 백업 설정(배지·모달) · 편집 비밀번호 잠금(배지·해제·변경·끄기) ·
   샘플 데이터 관리(넣기/비우기)
   ===================================================================== */
(function (EFM) {
  'use strict';

  var state = EFM.state;
  var $ = EFM.$, $$ = EFM.$$, esc = EFM.esc;
  var toast = EFM.toast, api = EFM.api;

  /* ==================================================================
     자동 보조 백업 설정
     ================================================================== */
  function renderBackupBadge() {
    var s = state.settings; var el = $('#backupBtn'), txt = $('#backupBadgeText');
    if (!s || !el) return;
    var lb = s.last_backup;
    el.classList.remove('bk-ok', 'bk-err', 'bk-off');
    var label;
    if (s.auto_backup_enabled) {
      if (lb && lb.status === 'ok') { el.classList.add('bk-ok'); label = '백업 ON · ' + EFM.shortTime(lb.time); }
      else if (lb && lb.status === 'error') { el.classList.add('bk-err'); label = '백업 오류'; }
      else { label = '백업 ON · 대기'; }
    } else { el.classList.add('bk-off'); label = '백업 OFF'; }
    txt.textContent = label;
    el.title = '자동 보조 백업 설정 — 클릭하여 설정/지금 백업\n폴더: ' + (s.backup_dir || '(미설정)') +
      (lb ? '\n마지막 백업: ' + lb.time + ' · ' + (lb.status === 'ok' ? '성공' : '실패') + '\n' + (lb.message || '') : '\n마지막 백업: 없음');
  }

  function fmtInterval(v) {
    var n = Number(v || 0);
    return (Math.round(n * 100) / 100).toString();
  }
  function backupStatusHtml() {
    var s = state.settings || {};
    var lb = s.last_backup;
    if (!lb) {
      return '<div class="bs-title">마지막 백업</div><div class="bs-main">아직 백업 기록이 없습니다</div>' +
        '<div class="bs-sub">' + (s.auto_backup_enabled ? '백업 폴더가 설정되어 있어 곧 첫 자동 백업이 실행됩니다.' : '아래에 백업 폴더를 입력하고 저장하면 자동 백업이 켜집니다.') + '</div>';
    }
    var ok = lb.status === 'ok';
    return '<div class="bs-title">마지막 백업 <span class="status-pill ' + (ok ? 'ok' : 'bad') + '">' + (ok ? '성공' : '실패') + '</span></div>' +
      '<div class="bs-main">' + esc(lb.time || '') + '</div>' +
      '<div class="bs-sub">' + esc(lb.message || '') + '</div>' +
      (lb.file ? '<div class="bs-path mono">' + esc(lb.file) + '</div>' : '') +
      (lb.size ? '<div class="bs-sub">파일 크기: ' + (lb.size / 1024).toFixed(1) + ' KB</div>' : '');
  }
  function updateBackupStatusBox() {
    var box = $('#backupStatusBox'); if (!box) return;
    var lb = state.settings && state.settings.last_backup;
    box.className = 'backup-status ' + (lb ? (lb.status === 'error' ? 'err' : 'ok') : 'idle');
    box.innerHTML = backupStatusHtml();
    var nowBtn = $('#backupNowBtn');
    if (nowBtn && state.settings) nowBtn.disabled = !state.settings.backup_dir;
  }

  function openBackupModal() {
    var s = state.settings; if (!s) return;
    var lb = s.last_backup;
    var statusCls = lb ? (lb.status === 'error' ? 'err' : 'ok') : 'idle';
    EFM.openModal('자동 보조 백업 설정',
      '<div class="backup-status ' + statusCls + '" id="backupStatusBox">' + backupStatusHtml() + '</div>' +
      '<form id="modalForm" novalidate autocomplete="off">' +
        '<div class="form-error hidden" id="formError"></div>' +
        '<div class="field"><label for="bkDir">자동 백업 폴더 <span class="muted">(2차 드라이브 또는 공유 폴더)</span></label>' +
          '<input id="bkDir" type="text" maxlength="500" placeholder="예) D:\\전기설비_백업   또는   \\\\회사NAS\\백업\\전기설비" value="' + esc(s.backup_dir || '') + '">' +
          '<div class="hint">비워 두면 자동 백업을 사용하지 않습니다. 설비·부품·이력이 바뀌면 아래 주기마다 <b>facility_backup_날짜_시각.db</b> 로 안전하게 복사하고, 항상 최신인 <b>facility_latest.db</b> 도 함께 갱신합니다. 다른 드라이브·USB·NAS 폴더를 지정하면 이 PC 고장에 대비할 수 있습니다.</div>' +
        '</div>' +
        '<div class="form-grid" style="margin-top:12px">' +
          '<div class="field"><label for="bkKeep">보관 개수 (최근 N개)</label><input id="bkKeep" type="number" min="1" max="365" step="1" value="' + esc(s.backup_keep) + '"></div>' +
          '<div class="field"><label for="bkInt">자동 백업 주기 (분)</label><input id="bkInt" type="number" min="1" max="1440" step="1" value="' + esc(fmtInterval(s.backup_interval_minutes)) + '"></div>' +
        '</div>' +
        '<div class="backup-actions">' +
          '<button type="button" class="btn" id="backupNowBtn"' + (s.backup_dir ? '' : ' disabled') + '>💾 지금 백업</button>' +
          '<a class="btn" href="/api/backup?format=db" download>⬇ DB 백업 다운로드</a>' +
          '<span class="spacer"></span>' +
          '<button type="button" class="btn" data-close>닫기</button>' +
          '<button type="submit" class="btn btn-primary" id="modalSubmit">설정 저장</button>' +
        '</div>' +
      '</form>', { wide: true });

    $('#modalForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var dir = $('#bkDir').value.trim();
      var keep = Number($('#bkKeep').value);
      var interval = Number($('#bkInt').value);
      if (!Number.isFinite(keep) || keep < 1 || keep > 365 || Math.floor(keep) !== keep) { EFM.setFormError('보관 개수는 1~365 사이의 정수로 입력하세요.'); $('#bkKeep').focus(); return; }
      if (!Number.isFinite(interval) || interval < 1 || interval > 1440) { EFM.setFormError('자동 백업 주기는 1~1440분 사이로 입력하세요.'); $('#bkInt').focus(); return; }
      var btn = $('#modalSubmit'); btn.disabled = true;
      api('/api/settings', { method: 'PUT', body: { backup_dir: dir, backup_keep: keep, backup_interval_minutes: interval } }).then(function (res) {
        state.settings = res;
        renderBackupBadge();
        toast(dir ? '백업 설정이 저장되었습니다. 잠시 후 첫 백업이 실행됩니다.' : '자동 백업을 사용하지 않도록 설정했습니다.');
        openBackupModal();
        if (dir) {
          setTimeout(function () {
            EFM.refreshSettings().then(function () {
              if ($('#backupStatusBox')) updateBackupStatusBox();
            });
          }, 1800);
        }
      }).catch(function (err) { EFM.setFormError(err.message); btn.disabled = false; });
    });

    $('#backupNowBtn').addEventListener('click', function () {
      EFM.setFormError('');
      var nowBtn = $('#backupNowBtn');
      var old = nowBtn.textContent;
      nowBtn.disabled = true; nowBtn.textContent = '백업 중…';
      api('/api/backup/now', { method: 'POST', body: {} }).then(function (res) {
        if (res.settings) state.settings = res.settings;
        if (res.last_backup) state.settings.last_backup = res.last_backup;
        renderBackupBadge(); updateBackupStatusBox();
        toast('지금 백업을 완료했습니다.');
        return EFM.refreshAll(true);
      }).catch(function (err) {
        nowBtn.textContent = old;
        EFM.setFormError(err.message);
        if (err.data && err.data.last_backup && state.settings) {
          state.settings.last_backup = err.data.last_backup;
          renderBackupBadge(); updateBackupStatusBox();
        } else {
          EFM.refreshSettings().then(function () { if ($('#backupStatusBox')) updateBackupStatusBox(); });
        }
      });
    });
  }

  /* ==================================================================
     편집 비밀번호 잠금 (v1.1)
     ================================================================== */
  function getEditToken() { return state.editToken || ''; }
  function setEditToken(tok) {
    state.editToken = tok || '';
    try { if (state.editToken) sessionStorage.setItem(EFM.LS_EDIT_TOKEN, state.editToken); else sessionStorage.removeItem(EFM.LS_EDIT_TOKEN); } catch (e) {}
  }
  function clearEditToken() { setEditToken(''); }
  function syncLockFlagsFromSettings(s) {
    var on = !!(s && s.edit_lock_enabled);
    if (on && !state.editLockEnabled && !state.editToken) state.editUnlocked = false;
    state.editLockEnabled = on;
    if (!on) state.editUnlocked = true;
  }
  function isEditLocked() { return !!(state.editLockEnabled && !state.editUnlocked); }

  function renderLockBadge() {
    var el = $('#lockBtn'); if (!el) return;
    var icon = $('#lockIcon'), txt = $('#lockBadgeText');
    if (!icon || !txt) return;
    el.classList.remove('lk-locked', 'lk-ok');
    if (!state.editLockEnabled) {
      icon.textContent = '🔓'; txt.textContent = '편집 허용';
      el.classList.add('lk-ok');
      el.title = '편집 잠금 꺼짐 — 누구나 편집 가능. 클릭하여 편집 비밀번호 설정';
    } else if (state.editUnlocked) {
      icon.textContent = '🔓'; txt.textContent = '편집 허용 · 잠금 ON';
      el.classList.add('lk-ok');
      el.title = '편집 잠금 켜짐 · 이 브라우저는 편집 허용 상태 — 클릭하여 비밀번호 변경 / 지금 잠그기 / 잠금 끄기';
    } else {
      icon.textContent = '🔒'; txt.textContent = '읽기 전용';
      el.classList.add('lk-locked');
      el.title = '편집 잠금 켜짐 · 보기만 가능 — 클릭하여 비밀번호 입력';
    }
  }

  function refreshAuthStatus() {
    return api('/api/auth/status').then(function (st) {
      state.editLockEnabled = !!st.edit_lock_enabled;
      state.editUnlocked = !st.edit_lock_enabled || !!st.unlocked;
      if (st.edit_lock_enabled && !st.unlocked && state.editToken) setEditToken('');
      renderLockBadge();
    }).catch(function () {});
  }

  function handleEditLocked() {
    toast('편집 잠금이 켜져 있습니다. 비밀번호를 입력해 주세요.', 'err');
    openLockModal('unlock');
  }

  function ensureEditable() {
    if (!isEditLocked()) return true;
    openLockModal('unlock');
    return false;
  }

  function openLockModal(forceMode) {
    var mode = forceMode || (!state.editLockEnabled ? 'enable' : (state.editUnlocked ? 'manage' : 'unlock'));
    if (mode === 'enable') {
      EFM.openModal('🔒 편집 비밀번호 잠금 설정',
        '<div class="lock-box"><b>편집 잠금을 켜면</b> 설비·부품·이력의 추가/수정/삭제, 일괄 가져오기, 설정 변경에 비밀번호가 필요합니다.<br>보기(설비 트리·부품·이력·CSV 내보내기·양식 다운로드)는 <b>비밀번호 없이 누구나</b> 볼 수 있습니다.</div>' +
        '<form id="modalForm" novalidate autocomplete="off">' +
          '<div class="form-error hidden" id="formError"></div>' +
          '<div class="field"><label for="lockPw1">새 편집 비밀번호 (4자 이상) <span class="req">*</span></label><input id="lockPw1" type="password" maxlength="128" autocomplete="new-password" placeholder="예) 1234"></div>' +
          '<div class="field" style="margin-top:9px"><label for="lockPw2">비밀번호 확인 <span class="req">*</span></label><input id="lockPw2" type="password" maxlength="128" autocomplete="new-password" placeholder="한 번 더 입력"></div>' +
          '<div class="hint" style="font-size:11.5px; color:var(--dim); margin-top:8px; line-height:1.6;">비밀번호는 서버의 data/settings.json 에 <b>SHA-256 해시</b>로만 저장됩니다. (잊으려면 서버의 data/settings.json 에서 edit_password_hash 를 빈 값으로 고치면 잠금이 풀립니다.) 잠금을 켜도 이 브라우저는 바로 편집 허용 상태로 유지됩니다.</div>' +
          '<div class="modal-actions"><button type="button" class="btn" data-close>취소</button><button type="submit" class="btn btn-primary" id="modalSubmit">잠금 켜기</button></div>' +
        '</form>', { small: false });
      $('#modalForm').addEventListener('submit', function (ev) {
        ev.preventDefault(); EFM.setFormError('');
        var p1 = $('#lockPw1').value, p2 = $('#lockPw2').value;
        if (p1.trim().length < 4) { EFM.setFormError('편집 비밀번호는 4자 이상으로 설정하세요.'); $('#lockPw1').focus(); return; }
        if (p1 !== p2) { EFM.setFormError('비밀번호와 비밀번호 확인이 서로 다릅니다.'); $('#lockPw2').focus(); return; }
        var btn = $('#modalSubmit'); btn.disabled = true;
        api('/api/settings', { method: 'PUT', body: { edit_password: p1 } }).then(function (res) {
          state.settings = res;
          state.editLockEnabled = !!res.edit_lock_enabled;
          if (res.token) { setEditToken(res.token); state.editUnlocked = true; } else { state.editUnlocked = false; }
          renderLockBadge(); renderBackupBadge();
          EFM.closeModal();
          toast('편집 잠금이 켜졌습니다. 이 브라우저는 바로 편집할 수 있습니다.');
        }).catch(function (err) { btn.disabled = false; EFM.setFormError(err.message); });
      });
      return;
    }
    if (mode === 'unlock') {
      EFM.openModal('🔒 편집 잠금 — 비밀번호 입력',
        '<div class="lock-box locked"><b>🔒 현재 읽기 전용 상태입니다.</b><br>보기는 자유롭게 할 수 있습니다. 설비·부품·이력을 추가/수정/삭제하거나 일괄 가져오기·설정 변경을 하려면 편집 비밀번호를 입력하세요.</div>' +
        '<form id="modalForm" novalidate autocomplete="off">' +
          '<div class="form-error hidden" id="formError"></div>' +
          '<div class="field"><label for="lockPw">편집 비밀번호 <span class="req">*</span></label><input id="lockPw" type="password" maxlength="128" autocomplete="current-password" placeholder="비밀번호 입력"></div>' +
          '<div class="hint" style="font-size:11.5px; color:var(--dim); margin-top:8px; line-height:1.6;">해제하면 이 브라우저에서 12시간 동안(또는 브라우저 탭을 닫을 때까지) 편집할 수 있습니다.</div>' +
          '<div class="modal-actions"><button type="button" class="btn" data-close>취소</button><button type="submit" class="btn btn-primary" id="modalSubmit">잠금 해제</button></div>' +
        '</form>', { small: false });
      $('#modalForm').addEventListener('submit', function (ev) {
        ev.preventDefault(); EFM.setFormError('');
        var pw = $('#lockPw').value;
        if (!pw) { EFM.setFormError('비밀번호를 입력하세요.'); $('#lockPw').focus(); return; }
        var btn = $('#modalSubmit'); btn.disabled = true; btn.textContent = '확인 중…';
        api('/api/auth/unlock', { method: 'POST', body: { password: pw } }).then(function (res) {
          if (res.token) setEditToken(res.token);
          state.editLockEnabled = true; state.editUnlocked = true;
          renderLockBadge(); EFM.closeModal();
          toast('편집이 허용되었습니다. 이제 설비·부품·이력을 수정할 수 있습니다.');
        }).catch(function (err) { btn.disabled = false; btn.textContent = '잠금 해제'; EFM.setFormError(err.message); try { $('#lockPw').select(); } catch (e) {} });
      });
      return;
    }
    // manage: 잠금 ON + 이 브라우저 편집 허용
    EFM.openModal('🔓 편집 비밀번호 잠금 관리',
      '<div class="lock-box on"><b>🔓 편집 잠금이 켜져 있습니다.</b><br>이 브라우저는 편집 허용 상태입니다. 보기는 다른 동료들도 비밀번호 없이 자유롭게 할 수 있습니다.</div>' +
      '<div class="lock-section"><h3>⚡ 지금 이 브라우저 잠그기</h3>' +
        '<div class="hint" style="font-size:11.5px; color:var(--dim);">이 브라우저의 편집 권한을 바로 해제하고 읽기 전용으로 바꿉니다. (다른 PC 의 해제 상태는 그대로입니다.)</div>' +
        '<div class="lock-actions"><button type="button" class="btn btn-danger" id="lockNowBtn">🔒 지금 잠그기</button></div></div>' +
      '<div class="lock-section"><h3>🔑 비밀번호 변경</h3>' +
        '<form id="lockChangeForm" novalidate autocomplete="off">' +
          '<div class="form-error hidden" id="formError"></div>' +
          '<div class="field"><label for="lockNew1">새 편집 비밀번호 (4자 이상)</label><input id="lockNew1" type="password" maxlength="128" autocomplete="new-password" placeholder="새 비밀번호"></div>' +
          '<div class="field"><label for="lockNew2">새 비밀번호 확인</label><input id="lockNew2" type="password" maxlength="128" autocomplete="new-password" placeholder="한 번 더 입력"></div>' +
          '<div class="lock-actions"><button type="submit" class="btn btn-primary" id="lockChangeBtn">비밀번호 변경</button></div>' +
        '</form></div>' +
      '<div class="lock-section"><h3>🔓 잠금 끄기</h3>' +
        '<div class="hint" style="font-size:11.5px; color:var(--dim);">편집 비밀번호를 삭제하고 누구나 편집할 수 있게 합니다.</div>' +
        '<div class="lock-actions"><button type="button" class="btn btn-danger-solid" id="lockDisableBtn">잠금 끄기</button></div></div>' +
      '<div class="modal-actions"><button type="button" class="btn" data-close>닫기</button></div>', { small: false });

    $('#lockNowBtn').addEventListener('click', function () {
      var b = this; b.disabled = true;
      api('/api/auth/lock', { method: 'POST', body: {} }).then(function () {
        clearEditToken(); state.editUnlocked = false; renderLockBadge(); EFM.closeModal();
        toast('이 브라우저가 읽기 전용(잠김)으로 바뀌었습니다.', 'info');
      }).catch(function (err) { b.disabled = false; toast(err.message, 'err'); });
    });
    $('#lockChangeForm').addEventListener('submit', function (ev) {
      ev.preventDefault(); EFM.setFormError('');
      var p1 = $('#lockNew1').value, p2 = $('#lockNew2').value;
      if (p1.trim().length < 4) { EFM.setFormError('새 비밀번호는 4자 이상으로 설정하세요.'); $('#lockNew1').focus(); return; }
      if (p1 !== p2) { EFM.setFormError('새 비밀번호와 확인이 서로 다릅니다.'); $('#lockNew2').focus(); return; }
      var btn = $('#lockChangeBtn'); btn.disabled = true;
      api('/api/settings', { method: 'PUT', body: { edit_password: p1 } }).then(function (res) {
        state.settings = res; state.editLockEnabled = !!res.edit_lock_enabled;
        if (res.token) { setEditToken(res.token); state.editUnlocked = true; }
        renderLockBadge(); EFM.closeModal();
        toast('편집 비밀번호가 변경되었습니다. 다른 PC 는 새 비밀번호로 다시 해제해야 합니다.');
      }).catch(function (err) { btn.disabled = false; EFM.setFormError(err.message); });
    });
    $('#lockDisableBtn').addEventListener('click', function () {
      var b = this; b.disabled = true; b.textContent = '끄는 중…';
      api('/api/settings', { method: 'PUT', body: { edit_lock_enabled: false } }).then(function (res) {
        state.settings = res; state.editLockEnabled = false; state.editUnlocked = true;
        clearEditToken(); renderLockBadge(); renderBackupBadge(); EFM.closeModal();
        toast('편집 잠금을 껐습니다. 이제 누구나 편집할 수 있습니다.', 'info');
      }).catch(function (err) { b.disabled = false; b.textContent = '잠금 끄기'; EFM.setFormError(err.message); });
    });
  }

  /* ==================================================================
     샘플 데이터 관리
     ================================================================== */
  function loadSampleData() {
    return api('/api/sample/load', { method: 'POST', body: {} }).then(function (res) {
      toast('샘플 데이터를 넣었습니다 — 설비 ' + res.loaded.equipment + ' · 부품 ' + res.loaded.parts + ' · 이력 ' + res.loaded.logs + '건');
      state.expandedInit = false;
      return EFM.refreshAll();
    }).catch(function (e) { toast(e.message, 'err'); });
  }

  function openSampleModal() {
    var d = state.dashboard; if (!d) return;
    var sc = d.sample_counts, tt = d.totals;
    var totalSample = sc.equipment + sc.parts + sc.logs;
    var totalAll = tt.equipment + tt.parts + tt.logs;
    var userEq = tt.equipment - sc.equipment, userParts = tt.parts - sc.parts, userLogs = tt.logs - sc.logs;

    if (totalAll === 0) {
      EFM.openModal('샘플 데이터',
        '<div class="confirm-box"><div class="confirm-msg">현재 등록된 자료가 없습니다.<br>테스트용 샘플 데이터(설비 ' + EFM.SAMPLE_INFO.eq + '대 · 부품 ' + EFM.SAMPLE_INFO.parts + '종 · 이력 ' + EFM.SAMPLE_INFO.logs + '건)를 다시 넣을 수 있습니다.</div>' +
        '<div class="form-error hidden" id="formError"></div>' +
        '<div class="confirm-actions"><button type="button" class="btn" data-close>닫기</button><button type="button" class="btn btn-primary" id="loadSampleBtn">샘플 데이터 넣기</button></div></div>', { small: true });
      $('#loadSampleBtn').addEventListener('click', function () { loadSampleData().then(EFM.closeModal); });
      return;
    }

    var summary = '<div class="sample-summary">' +
      '<div><span class="muted">샘플 데이터</span><b>설비 ' + sc.equipment + ' · 부품 ' + sc.parts + ' · 이력 ' + sc.logs + '</b></div>' +
      '<div><span class="muted">직접 입력한 자료</span><b>설비 ' + userEq + ' · 부품 ' + userParts + ' · 이력 ' + userLogs + '</b></div></div>';
    var msg = totalSample > 0
      ? '샘플로 표시된 자료만 삭제합니다. 직접 추가·입력한 자료는 그대로 유지됩니다.<br>실제 자료 입력을 시작하기 전에 실행하세요.'
      : '샘플 데이터는 없고 직접 입력한 자료만 ' + (tt.equipment + tt.parts + tt.logs) + '건 있습니다.<br>전체를 비우려면 아래 항목을 체크하세요. <span class="muted">이 작업은 되돌릴 수 없습니다.</span>';
    EFM.openModal('샘플 데이터 비우기',
      '<div class="confirm-box">' + summary + '<div class="confirm-msg">' + msg + '</div>' +
      '<label class="chk"><input type="checkbox" id="sampleAll"> 직접 입력한 자료까지 모두 삭제 (전체 초기화)</label>' +
      '<div class="form-error hidden" id="formError"></div>' +
      '<div class="confirm-actions"><button type="button" class="btn" data-close>취소</button>' +
      '<button type="button" class="btn btn-danger-solid" id="sampleDoBtn">' + (totalSample > 0 ? '샘플 데이터 비우기' : '전체 자료 비우기') + '</button></div></div>', { small: true });
    $('#sampleDoBtn').addEventListener('click', function () {
      var allChk = $('#sampleAll').checked;
      if (totalSample === 0 && !allChk) { EFM.setFormError('샘플 데이터가 없습니다. 모두 삭제하려면 위 항목을 체크하세요.'); return; }
      var btn = $('#sampleDoBtn'); btn.disabled = true;
      api('/api/sample/clear', { method: 'POST', body: { all: allChk } }).then(function (res) {
        EFM.closeModal();
        state.selectedId = null; state.detailOpen = false;
        toast('삭제 완료 — 설비 ' + res.deleted.equipment + ' · 부품 ' + res.deleted.parts + ' · 이력 ' + res.deleted.logs + '건');
        return EFM.refreshAll();
      }).catch(function (err) { btn.disabled = false; EFM.setFormError(err.message); });
    });
  }

  EFM.renderBackupBadge = renderBackupBadge;
  EFM.updateBackupStatusBox = updateBackupStatusBox;
  EFM.openBackupModal = openBackupModal;
  EFM.getEditToken = getEditToken;
  EFM.setEditToken = setEditToken;
  EFM.clearEditToken = clearEditToken;
  EFM.syncLockFlagsFromSettings = syncLockFlagsFromSettings;
  EFM.isEditLocked = isEditLocked;
  EFM.renderLockBadge = renderLockBadge;
  EFM.refreshAuthStatus = refreshAuthStatus;
  EFM.handleEditLocked = handleEditLocked;
  EFM.ensureEditable = ensureEditable;
  EFM.openLockModal = openLockModal;
  EFM.loadSampleData = loadSampleData;
  EFM.openSampleModal = openSampleModal;
})(window.EFM);
