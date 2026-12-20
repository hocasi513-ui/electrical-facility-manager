/* =====================================================================
   전기 설비 관리 시스템 v1.2 — app.js
   대시보드 카드 · 탭 · 전체 렌더 오케스트레이션 · 점검 경고 모달 ·
   이벤트 연결 · 시작(init)
   ===================================================================== */
(function (EFM) {
  'use strict';

  var state = EFM.state;
  var $ = EFM.$, $$ = EFM.$$, esc = EFM.esc, norm = EFM.norm, fmtNum = EFM.fmtNum;
  var toast = EFM.toast, api = EFM.api;

  /* ---------------- 통계 카드 ---------------- */
  function renderStats() {
    var d = state.dashboard; if (!d) return;
    var sc = d.status_counts || {};
    $('#statTotal').textContent = fmtNum(d.total_equipment);
    $('#statTotalSub').textContent = '정상 ' + (sc['정상'] || 0) + ' · 대기 ' + (sc['대기'] || 0) + ' · 점검필요 ' + (sc['점검필요'] || 0) + ' · 고장 ' + (sc['고장'] || 0);
    $('#statAlert').textContent = fmtNum(d.alert.total);
    $('#statAlertSub').textContent = '점검필요 ' + sc['점검필요'] + ' · 고장 ' + sc['고장'] + ' · 기한경과 ' + d.alert.overdue + ' · 임박 ' + d.upcoming.total;
    $('#statLow').textContent = fmtNum(d.low_stock.total);
    $('#statLowSub').textContent = '전체 부품 ' + d.total_parts + '종 · 총 재고 ' + fmtNum(d.total_stock_qty) + '개';
    $('#statLogs').textContent = fmtNum(d.recent_logs_30d);
    $('#statLogsSub').textContent = '최근 30일 · 전체 ' + d.logs_total + '건';
    $('#cardAlert').classList.toggle('alert-hot', d.alert.total > 0);
    $('#cardLow').classList.toggle('alert-hot', d.low_stock.total > 0);
  }

  /* ---------------- 탭 ---------------- */
  function renderTabs() {
    var q = norm(state.search);
    var eqN = q ? state.equipment.filter(function (e) { return EFM.equipMatches(e, q); }).length : state.equipment.length;
    var ptN = q ? state.parts.filter(function (p) { return EFM.partMatches(p, q); }).length : state.parts.length;
    var lgN = q ? state.logs.filter(function (l) { return EFM.logMatches(l, q); }).length : state.logs.length;
    $('#tabCountEquip').textContent = eqN;
    $('#tabCountParts').textContent = ptN;
    $('#tabCountLogs').textContent = lgN;
    $('#tabsNote').textContent = q ? ('검색어 "' + state.search + '" — 설비 ' + eqN + ' · 부품 ' + ptN + ' · 이력 ' + lgN + '건') : '30초마다 자동 새로고침';
  }

  /* ---------------- 전체 렌더 ---------------- */
  function renderAll() {
    renderStats();
    EFM.renderFilterOptions();
    renderTabs();
    EFM.renderTree();
    EFM.renderDetail();
    EFM.renderParts();
    EFM.renderLogs();
    EFM.renderBackupBadge();
    EFM.renderLockBadge();
  }

  /* ---------------- 탭 전환 ---------------- */
  function switchView(view) {
    state.view = view;
    $$('.tab').forEach(function (t) { t.classList.toggle('active', t.dataset.view === view); });
    ['equipment', 'parts', 'logs'].forEach(function (v) {
      var el = $('#view-' + v);
      if (el) el.classList.toggle('hidden', v !== view);
    });
  }

  /* ---------------- 경고/부족 목록 모달 ---------------- */
  function openAlertModal() {
    var d = state.dashboard; if (!d) return;
    var items = d.alert.items || [];
    var up = d.upcoming.items || [];
    var html = '<div class="confirm-box">';
    if (!items.length) html += '<div class="confirm-msg"><b>점검 필요 / 이상 설비가 없습니다.</b></div>';
    else {
      html += '<div class="confirm-msg"><b>점검 필요 / 이상 설비 ' + items.length + '대</b></div>';
      html += items.map(function (a) {
        return '<button type="button" class="btn alert-row" data-goto-alert="' + a.id + '" style="justify-content:space-between; width:100%; text-align:left">' +
          '<span><b>' + esc(a.name) + '</b> <span class="muted">' + esc(a.category) + (a.code ? ' · ' + esc(a.code) : '') + '</span>' +
          '<span style="margin-left:8px">' + a.reasons.map(function (r) { return '<span class="wt ' + (r === '고장' ? 'wt-red' : 'wt-cyan') + '">' + esc(r) + '</span>'; }).join(' ') + '</span></span>' +
          '<span class="mono ' + (a.days != null && a.days <= 0 ? 'date-over' : '') + '">' + (a.next_inspection ? esc(a.next_inspection) + (a.days != null ? ' (D' + (a.days <= 0 ? '+' + (-a.days) : '-' + a.days) + ')' : '') : '-') + '</span></button>';
      }).join('');
    }
    if (up.length) {
      html += '<div class="confirm-msg" style="margin-top:6px"><b>' + d.upcoming.days + '일 이내 점검 예정 ' + up.length + '대</b></div>';
      html += up.map(function (a) {
        return '<button type="button" class="btn alert-row" data-goto-alert="' + a.id + '" style="justify-content:space-between; width:100%; text-align:left">' +
          '<span><b>' + esc(a.name) + '</b> <span class="muted">' + esc(a.category) + '</span></span>' +
          '<span class="mono date-soon">' + esc(a.next_inspection) + ' (D-' + a.days_left + ')</span></button>';
      }).join('');
    }
    html += '<div class="confirm-actions"><button type="button" class="btn" data-close>닫기</button></div></div>';
    EFM.openModal('점검 필요 / 이상 설비', html, { small: false });
    $$('#modalBody [data-goto-alert]').forEach(function (b) {
      b.addEventListener('click', function () {
        var id = Number(b.dataset.gotoAlert);
        EFM.closeModal(); switchView('equipment'); EFM.selectEquip(id);
      });
    });
  }

  /* ---------------- 이벤트 연결 ---------------- */
  function bindEvents() {
    // 검색
    var searchInput = $('#globalSearch'), searchClear = $('#searchClear');
    var applySearch = EFM.debounce(function () {
      state.search = searchInput.value.trim();
      searchClear.classList.toggle('hidden', !searchInput.value);
      renderTabs(); EFM.renderTree(); EFM.renderParts(); EFM.renderLogs();
    }, 120);
    searchInput.addEventListener('input', applySearch);
    searchClear.addEventListener('click', function () {
      searchInput.value = ''; searchInput.focus();
      state.search = ''; searchClear.classList.add('hidden');
      renderTabs(); EFM.renderTree(); EFM.renderParts(); EFM.renderLogs();
    });

    // 탭
    $$('.tab').forEach(function (t) {
      t.addEventListener('click', function () { switchView(t.dataset.view); });
    });

    // 통계 카드
    $('#cardTotal').addEventListener('click', function () {
      state.f.cat = ''; state.f.status = ''; state.search = ''; searchInput.value = ''; searchClear.classList.add('hidden');
      renderAll(); switchView('equipment');
    });
    $('#cardAlert').addEventListener('click', openAlertModal);
    $('#cardLow').addEventListener('click', function () {
      state.f.partLow = true; $('#fPartLow').checked = true;
      state.f.partEquip = ''; state.search = ''; searchInput.value = ''; searchClear.classList.add('hidden');
      renderAll(); switchView('parts');
    });
    $('#cardLogs').addEventListener('click', function () { switchView('logs'); });

    // 설비 트리
    $('#equipTableBody').addEventListener('click', function (ev) {
      var tgl = ev.target.closest('[data-toggle]');
      if (tgl) {
        ev.stopPropagation();
        var id = Number(tgl.dataset.toggle);
        if (state.expanded.has(id)) state.expanded.delete(id); else state.expanded.add(id);
        EFM.renderTree();
        return;
      }
      var row = ev.target.closest('tr[data-id]');
      if (row) EFM.selectEquip(Number(row.dataset.id));
    });
    $('#fCat').addEventListener('change', function () { state.f.cat = $('#fCat').value; EFM.renderTree(); });
    $('#fStatus').addEventListener('change', function () { state.f.status = $('#fStatus').value; EFM.renderTree(); });
    /* v1.2 — [모두 펼치기] / [모두 접기] */
    $('#expandAllBtn').addEventListener('click', EFM.expandAll);
    $('#collapseAllBtn').addEventListener('click', EFM.collapseAll);

    // 상세 패널
    $('#detailPanel').addEventListener('click', function (ev) {
      var act = ev.target.closest('[data-action]');
      if (act) {
        var a = act.dataset.action;
        if (a === 'close-detail') { state.detailOpen = false; EFM.renderDetail(); return; }
        if (a === 'edit-equip') { if (!EFM.ensureEditable()) return; EFM.openEquipModal(state.selectedId); return; }
        if (a === 'add-child') { if (!EFM.ensureEditable()) return; EFM.openEquipModal(null, { parent_id: state.selectedId }); return; }
        if (a === 'add-log') { if (!EFM.ensureEditable()) return; EFM.openLogModal({ equipment_id: state.selectedId }); return; }
        if (a === 'add-part') { if (!EFM.ensureEditable()) return; EFM.openPartModal(null, { equipment_id: state.selectedId }); return; }
        if (a === 'delete-equip') { if (!EFM.ensureEditable()) return; EFM.confirmDeleteEquip(state.selectedId); return; }
        if (a === 'goto-equip') { EFM.selectEquip(Number(act.dataset.id)); return; }
        return;
      }
      var lk = ev.target.closest('[data-goto-equip]');
      if (lk) EFM.selectEquip(Number(lk.dataset.gotoEquip));
    });
    $('#drawerBackdrop').addEventListener('click', function () { state.detailOpen = false; EFM.renderDetail(); });

    // 부품 테이블
    $('#fPartEquip').addEventListener('change', function () { state.f.partEquip = $('#fPartEquip').value; EFM.renderParts(); });
    $('#fPartLow').addEventListener('change', function () { state.f.partLow = $('#fPartLow').checked; EFM.renderParts(); });
    $('#addPartBtn').addEventListener('click', function () {
      if (!EFM.ensureEditable()) return;
      EFM.openPartModal(null, state.f.partEquip ? { equipment_id: Number(state.f.partEquip) } : {});
    });
    $('#partsTableBody').addEventListener('click', function (ev) {
      var lk = ev.target.closest('[data-goto-equip]');
      if (lk) { switchView('equipment'); EFM.selectEquip(Number(lk.dataset.gotoEquip)); return; }
      var dec = ev.target.closest('[data-part-dec]'); if (dec) { if (!EFM.ensureEditable()) return; EFM.adjustPartQuick(Number(dec.dataset.partDec), -1); return; }
      var inc = ev.target.closest('[data-part-inc]'); if (inc) { if (!EFM.ensureEditable()) return; EFM.adjustPartQuick(Number(inc.dataset.partInc), 1); return; }
      var adj = ev.target.closest('[data-part-adjust]'); if (adj) { if (!EFM.ensureEditable()) return; EFM.openAdjustModal(Number(adj.dataset.partAdjust)); return; }
      var ed = ev.target.closest('[data-part-edit]'); if (ed) { if (!EFM.ensureEditable()) return; EFM.openPartModal(Number(ed.dataset.partEdit)); return; }
      var del = ev.target.closest('[data-part-del]'); if (del) { if (!EFM.ensureEditable()) return; EFM.confirmDeletePart(Number(del.dataset.partDel)); return; }
    });

    // 이력 테이블
    $('#fLogEquip').addEventListener('change', function () { state.f.logEquip = $('#fLogEquip').value; EFM.renderLogs(); });
    $('#fLogType').addEventListener('change', function () { state.f.logType = $('#fLogType').value; EFM.renderLogs(); });
    $('#addLogBtn').addEventListener('click', function () {
      if (!EFM.ensureEditable()) return;
      var preset = {};
      if (state.f.logEquip && state.f.logEquip !== '0') preset.equipment_id = Number(state.f.logEquip);
      EFM.openLogModal(preset);
    });
    $('#logsTableBody').addEventListener('click', function (ev) {
      var lk = ev.target.closest('[data-goto-equip]');
      if (lk) { switchView('equipment'); EFM.selectEquip(Number(lk.dataset.gotoEquip)); return; }
      var del = ev.target.closest('[data-log-del]'); if (del) { if (!EFM.ensureEditable()) return; EFM.confirmDeleteLog(Number(del.dataset.logDel)); }
    });

    // 상단 바
    $('#importBtn').addEventListener('click', EFM.openImportModal);
    $('#catMgrBtn').addEventListener('click', EFM.openCategoryModal);
    $('#fieldMgrBtn').addEventListener('click', function () { EFM.openFieldModal(); });
    $('#addEquipBtn').addEventListener('click', function () { if (!EFM.ensureEditable()) return; EFM.openEquipModal(null, {}); });
    $('#clearSampleBtn').addEventListener('click', function () { if (!EFM.ensureEditable()) return; EFM.openSampleModal(); });
    $('#workerChip').addEventListener('click', EFM.openWorkerModal);
    $('#backupBtn').addEventListener('click', function () { if (!EFM.ensureEditable()) return; EFM.openBackupModal(); });
    $('#lockBtn').addEventListener('click', function () { EFM.openLockModal(); });
    $('#lanBadge').addEventListener('click', function () {
      var si = state.serverInfo;
      var url = si ? (si.primary_url || si.local_url) : location.origin;
      if (si && !si.lan_available) {
        toast('사내 네트워크 주소를 찾지 못했습니다. 랜선/Wi-Fi 연결을 확인하세요. (이 PC 주소: ' + si.local_url + ')', 'info');
        return;
      }
      EFM.copyText(url).then(function (ok) {
        if (ok) toast('동료 PC 접속 주소가 복사되었습니다: ' + url);
        else toast('주소를 직접 복사해 주세요: ' + url, 'info');
      });
    });

    // 내보내기 메뉴
    var exportMenu = $('#exportMenu');
    $('#exportBtn').addEventListener('click', function (ev) {
      ev.stopPropagation();
      exportMenu.classList.toggle('hidden');
    });
    exportMenu.addEventListener('click', function (ev) {
      if (ev.target.closest('a')) exportMenu.classList.add('hidden');
    });

    // 모달 닫기
    $('#modalClose').addEventListener('click', EFM.closeModal);
    $('#modalOverlay').addEventListener('mousedown', function (ev) {
      if (ev.target === $('#modalOverlay')) EFM.closeModal();
    });

    // 문서 전역 클릭
    document.addEventListener('click', function (ev) {
      if (!exportMenu.classList.contains('hidden') && !ev.target.closest('.menu-wrap')) exportMenu.classList.add('hidden');
      var cl = ev.target.closest('[data-close]');
      if (cl && cl.closest('#modalOverlay')) { EFM.closeModal(); return; }
      var lds = ev.target.closest('[data-load-sample]');
      if (lds) { if (!EFM.ensureEditable()) return; EFM.loadSampleData(); return; }
      if (ev.target.closest('[data-add-equip]')) { if (!EFM.ensureEditable()) return; EFM.openEquipModal(null, {}); return; }
      if (ev.target.closest('[data-add-part]')) { if (!EFM.ensureEditable()) return; EFM.openPartModal(null, {}); return; }
      if (ev.target.closest('[data-add-log]')) { if (!EFM.ensureEditable()) return; EFM.openLogModal({}); return; }
      if (ev.target.closest('[data-reset-filters]')) {
        state.f.cat = ''; state.f.status = '';
        state.search = ''; searchInput.value = ''; searchClear.classList.add('hidden');
        renderAll(); return;
      }
      if (ev.target.closest('[data-reset-part-filters]')) {
        state.f.partEquip = ''; state.f.partLow = false; $('#fPartLow').checked = false;
        state.search = ''; searchInput.value = ''; searchClear.classList.add('hidden');
        renderAll(); return;
      }
      if (ev.target.closest('[data-reset-log-filters]')) {
        state.f.logEquip = ''; state.f.logType = '';
        state.search = ''; searchInput.value = ''; searchClear.classList.add('hidden');
        renderAll(); return;
      }
    });

    // 키보드
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') {
        if (state.modalOpen) { EFM.closeModal(); return; }
        if (!exportMenu.classList.contains('hidden')) { exportMenu.classList.add('hidden'); return; }
        if (state.detailOpen && EFM.isMobile()) { state.detailOpen = false; EFM.renderDetail(); return; }
      }
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') {
        ev.preventDefault(); searchInput.focus(); searchInput.select();
      }
    });

    // 창 크기 변경
    window.addEventListener('resize', EFM.debounce(function () { EFM.renderDetail(); }, 150));
  }

  /* ---------------- 시작 ---------------- */
  function init() {
    try { state.worker = localStorage.getItem(EFM.LS_WORKER) || ''; } catch (e) { state.worker = ''; }
    try { state.editToken = sessionStorage.getItem(EFM.LS_EDIT_TOKEN) || ''; } catch (e) { state.editToken = ''; }
    EFM.renderWorker();
    EFM.renderLockBadge();
    bindEvents();
    EFM.refreshServerInfo();
    EFM.refreshAll();
    EFM.refreshAuthStatus();
    setInterval(function () {
      if (document.hidden || state.modalOpen) return;
      EFM.refreshAll(true);
    }, 30000);
    setInterval(function () {
      if (document.hidden) return;
      EFM.refreshServerInfo();
      if (!state.modalOpen) {
        EFM.refreshSettings().then(function () { if ($('#backupStatusBox')) EFM.updateBackupStatusBox(); });
        EFM.refreshAuthStatus();
      }
    }, 60000);
  }

  EFM.renderStats = renderStats;
  EFM.renderTabs = renderTabs;
  EFM.renderAll = renderAll;
  EFM.switchView = switchView;
  EFM.openAlertModal = openAlertModal;
  EFM.bindEvents = bindEvents;
  EFM.init = init;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})(window.EFM);
