/* =====================================================================
   전기 설비 관리 시스템 v1.2 — logs.js
   유지보수 이력 목록 · 기록 추가(사용 부품 재고 원자적 차감) · 삭제 ·
   내 작업자 이름 설정
   ===================================================================== */
(function (EFM) {
  'use strict';

  var state = EFM.state;
  var $ = EFM.$, esc = EFM.esc, norm = EFM.norm;
  var toast = EFM.toast, api = EFM.api;

  /* ---------------- 이력 목록 ---------------- */
  function renderLogs() {
    var tbody = $('#logsTableBody');
    var q = norm(state.search);
    var list = state.logs.filter(function (l) {
      if (!EFM.matchEquipFilter(l.equipment_id, state.f.logEquip)) return false;
      if (state.f.logType && l.work_type !== state.f.logType) return false;
      if (q && !EFM.logMatches(l, q)) return false;
      return true;
    });
    $('#logsCountLabel').textContent = (list.length === state.logs.length) ? ('전체 ' + state.logs.length + '건') : ('표시 ' + list.length + ' / 전체 ' + state.logs.length + '건');
    if (!list.length) {
      if (!state.logs.length) {
        tbody.innerHTML = EFM.emptyRow(8, '<div class="empty-msg"><div class="empty-ico">🛠</div>등록된 유지보수 이력이 없습니다.<div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-add-log>➕ 유지보수 기록</button><button type="button" class="btn btn-sm" data-load-sample>샘플 데이터 넣기</button></div></div>');
      } else {
        tbody.innerHTML = EFM.emptyRow(8, '<div class="empty-msg">조건에 맞는 이력이 없습니다.<div class="empty-actions"><button type="button" class="btn btn-sm" data-reset-log-filters>필터 초기화</button></div></div>');
      }
      return;
    }
    tbody.innerHTML = list.map(function (l) {
      return '<tr data-id="' + l.id + '">' +
        '<td class="mono" style="white-space:nowrap">' + esc(l.work_date) + '</td>' +
        '<td>' + EFM.workBadge(l.work_type) + '</td>' +
        '<td>' + (l.equipment_id ? '<button type="button" class="link-btn" data-goto-equip="' + l.equipment_id + '">' + esc(l.equipment_name || '#' + l.equipment_id) + '</button>' : '<span class="muted">공통</span>') + '</td>' +
        '<td>' + (esc(l.worker) || '-') + '</td>' +
        '<td><div style="max-width:440px; white-space:pre-wrap; word-break:break-word">' + esc(l.description) + '</div>' + (l.notes ? '<div class="cell-sub">메모: ' + esc(l.notes) + '</div>' : '') + '</td>' +
        '<td>' + (l.part_name ? esc(l.part_name) : '<span class="muted">-</span>') + '</td>' +
        '<td class="num">' + (l.part_qty_used > 0 ? l.part_qty_used : '-') + '</td>' +
        '<td class="actions-cell"><button type="button" class="btn btn-sm btn-danger" data-log-del="' + l.id + '">삭제</button></td>' +
      '</tr>';
    }).join('');
  }

  /* ---------------- 유지보수 기록 모달 ---------------- */
  function openLogModal(preset) {
    var pre = preset || {};
    var selEq = pre.equipment_id != null ? pre.equipment_id : (state.selectedId != null ? state.selectedId : '');
    var eqOpts = '<option value="">— 공통 / 미지정 —</option>';
    EFM.treeOrder(state.equipment).forEach(function (o) {
      var x = o.e;
      eqOpts += '<option value="' + x.id + '"' + (String(selEq) === String(x.id) ? ' selected' : '') + '>' + '　'.repeat(o.depth) + esc(x.name) + (x.code ? ' (' + esc(x.code) + ')' : '') + '</option>';
    });
    var partOpts = '<option value="">— 사용 부품 없음 —</option>';
    state.parts.slice().sort(function (a, b) { return String(a.name).localeCompare(String(b.name), 'ko'); }).forEach(function (p) {
      partOpts += '<option value="' + p.id + '">' + esc(p.name) + (p.spec ? ' · ' + esc(p.spec) : '') + ' (재고 ' + p.stock_qty + '개)</option>';
    });
    var typeOpts = EFM.WORK_TYPES.map(function (t) { return '<option>' + t + '</option>'; }).join('');

    EFM.openModal('유지보수 기록 추가',
      '<form id="modalForm" novalidate autocomplete="off">' +
        '<div class="form-error hidden" id="formError"></div>' +
        '<div class="form-grid">' +
          '<div class="field"><label for="logEquip">설비</label><select id="logEquip">' + eqOpts + '</select></div>' +
          '<div class="field"><label for="logDate">작업일 <span class="req">*</span></label><input id="logDate" type="date" value="' + EFM.serverToday() + '"></div>' +
          '<div class="field"><label for="logType">작업 구분 <span class="req">*</span></label><select id="logType">' + typeOpts + '</select></div>' +
          '<div class="field"><label for="logWorker">작업자</label><input id="logWorker" type="text" maxlength="60" placeholder="이름" value="' + esc(state.worker || '') + '"></div>' +
          '<div class="field full"><label for="logDesc">작업 내용 <span class="req">*</span></label><textarea id="logDesc" rows="3" maxlength="4000" placeholder="예) MDP-1 절연저항 측정(500V): 120MΩ 이상 확인"></textarea></div>' +
          '<div class="field"><label for="logPart">사용 부품</label><select id="logPart">' + partOpts + '</select></div>' +
          '<div class="field"><label for="logQty">사용 수량</label><input id="logQty" type="number" min="0" step="1" value="0"></div>' +
          '<div class="field full check-row"><label class="chk"><input type="checkbox" id="logDeduct" checked> 재고에서 차감</label>' +
            '<label class="chk"><input type="checkbox" id="logUpdateLast" checked> 설비의 최근 점검일을 작업일로 갱신</label></div>' +
          '<div class="field full"><div id="logStockHint" class="stock-hint"></div></div>' +
          '<div class="field full"><label for="logNotes">비고</label><input id="logNotes" type="text" maxlength="2000" placeholder="추가 메모 (선택)"></div>' +
        '</div>' +
        '<div class="modal-actions"><button type="button" class="btn" data-close>취소</button><button type="submit" class="btn btn-primary" id="modalSubmit">기록 저장</button></div>' +
      '</form>', { wide: true });

    var partSel = $('#logPart'), qtyInput = $('#logQty'), deductChk = $('#logDeduct'), hint = $('#logStockHint');
    function updateHint() {
      var pid = partSel.value ? Number(partSel.value) : null;
      var qty = parseInt(qtyInput.value, 10) || 0;
      if (!pid) { hint.textContent = '사용한 부품이 있으면 선택하고 수량을 입력하세요. 선택한 부품은 재고에서 자동 차감됩니다.'; hint.className = 'stock-hint'; return; }
      var p = state.parts.find(function (x) { return x.id === pid; });
      if (!p) { hint.textContent = ''; hint.className = 'stock-hint'; return; }
      if (qty <= 0) { hint.textContent = p.name + ' — 현재 재고 ' + p.stock_qty + '개. 사용 수량을 입력하면 재고가 차감됩니다.'; hint.className = 'stock-hint'; return; }
      if (!deductChk.checked) { hint.textContent = p.name + ' — 재고 차감 없이 기록합니다. (현재 재고 ' + p.stock_qty + '개)'; hint.className = 'stock-hint'; return; }
      if (p.stock_qty < qty) { hint.textContent = '⚠ 재고 부족: ' + p.name + ' 현재 ' + p.stock_qty + '개, 필요 ' + qty + '개 — 저장할 수 없습니다.'; hint.className = 'stock-hint err'; return; }
      hint.textContent = p.name + ' — 현재 재고 ' + p.stock_qty + '개 → 작업 후 ' + (p.stock_qty - qty) + '개'; hint.className = 'stock-hint ok';
    }
    partSel.addEventListener('change', function () {
      if (partSel.value && (parseInt(qtyInput.value, 10) || 0) <= 0) qtyInput.value = 1;
      updateHint();
    });
    qtyInput.addEventListener('input', updateHint);
    deductChk.addEventListener('change', updateHint);
    updateHint();

    $('#modalForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var desc = $('#logDesc').value.trim();
      if (!desc) { EFM.setFormError('작업 내용을 입력하세요.'); $('#logDesc').focus(); return; }
      var partId = partSel.value ? Number(partSel.value) : null;
      var qty = parseInt(qtyInput.value, 10) || 0;
      if (partId && qty < 0) { EFM.setFormError('사용 수량은 0 이상이어야 합니다.'); return; }
      if (qty > 0 && !partId) { EFM.setFormError('사용한 부품을 선택하거나 사용 수량을 0으로 입력하세요.'); return; }
      var worker = $('#logWorker').value.trim();
      var body = {
        equipment_id: $('#logEquip').value ? Number($('#logEquip').value) : null,
        work_date: $('#logDate').value, work_type: $('#logType').value, worker: worker, description: desc,
        part_id: partId, part_qty_used: qty, deduct_stock: deductChk.checked,
        update_last_inspected: $('#logUpdateLast').checked, notes: $('#logNotes').value.trim()
      };
      var btn = $('#modalSubmit'); btn.disabled = true;
      api('/api/logs', { method: 'POST', body: body }).then(function (saved) {
        if (!state.worker && worker) persistWorker(worker);
        EFM.closeModal();
        var msg = '유지보수 기록이 저장되었습니다.';
        if (saved.stock_deducted && saved.part_name) msg = '기록 저장 · ' + saved.part_name + ' 재고 ' + (saved.stock_remaining + saved.part_qty_used) + ' → ' + saved.stock_remaining + '개';
        toast(msg);
        return EFM.refreshAll();
      }).catch(function (err) { EFM.setFormError(err.message); btn.disabled = false; });
    });
  }

  function confirmDeleteLog(id) {
    var l = state.logs.find(function (x) { return x.id === id; }); if (!l) return;
    var msg = '<b class="mono">' + esc(l.work_date) + '</b> ' + esc(l.work_type) + ' 기록을 삭제할까요?<br>' + esc(l.description).slice(0, 120) + (l.description && l.description.length > 120 ? '…' : '');
    if (l.part_id && l.part_qty_used > 0) msg += '<br><span class="muted">사용 부품(' + esc(l.part_name) + ' × ' + l.part_qty_used + ')의 재고는 자동으로 되돌려지지 않습니다.</span>';
    msg += '<br><span class="muted">이 작업은 되돌릴 수 없습니다.</span>';
    EFM.openConfirm({
      title: '유지보수 이력 삭제', message: msg, confirmLabel: '삭제', danger: true,
      onConfirm: function () {
        return api('/api/logs/' + id, { method: 'DELETE' }).then(function () {
          toast('유지보수 이력이 삭제되었습니다.');
          return EFM.refreshAll();
        });
      }
    });
  }

  /* ---------------- 내 작업자 이름 ---------------- */
  function persistWorker(name) {
    state.worker = name;
    try { if (name) localStorage.setItem(EFM.LS_WORKER, name); else localStorage.removeItem(EFM.LS_WORKER); } catch (e) {}
    renderWorker();
  }
  function renderWorker() {
    var el = $('#workerName');
    el.textContent = state.worker ? state.worker : '작업자 미설정';
    $('#workerChip').title = state.worker ? ('내 작업자 이름: ' + state.worker + ' (클릭하여 변경)') : '내 작업자 이름 설정 (클릭)';
  }
  function openWorkerModal() {
    EFM.openModal('내 작업자 이름',
      '<form id="modalForm" novalidate autocomplete="off">' +
        '<p class="modal-desc">유지보수 기록을 추가할 때 "작업자" 칸에 자동으로 채워집니다. 이 PC의 브라우저에만 저장됩니다.</p>' +
        '<div class="field"><label for="workerInput">작업자 이름</label><input id="workerInput" type="text" maxlength="60" placeholder="예) 홍길동" value="' + esc(state.worker) + '"></div>' +
        '<div class="modal-actions"><button type="button" class="btn" data-close>취소</button><button type="submit" class="btn btn-primary" id="modalSubmit">저장</button></div>' +
      '</form>', { small: true });
    $('#modalForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      var name = $('#workerInput').value.trim();
      persistWorker(name);
      EFM.closeModal();
      toast(name ? "작업자 이름이 '" + name + "'(으)로 설정되었습니다." : '작업자 이름을 지웠습니다.');
    });
  }

  EFM.renderLogs = renderLogs;
  EFM.openLogModal = openLogModal;
  EFM.confirmDeleteLog = confirmDeleteLog;
  EFM.persistWorker = persistWorker;
  EFM.renderWorker = renderWorker;
  EFM.openWorkerModal = openWorkerModal;
})(window.EFM);
