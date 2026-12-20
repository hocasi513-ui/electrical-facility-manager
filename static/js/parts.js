/* =====================================================================
   전기 설비 관리 시스템 v1.2 — parts.js
   부속 부품·재고 목록 · 부품 추가/수정/삭제 · 재고 입·출고/조정
   ===================================================================== */
(function (EFM) {
  'use strict';

  var state = EFM.state;
  var $ = EFM.$, $$ = EFM.$$, esc = EFM.esc, norm = EFM.norm, fmtNum = EFM.fmtNum;
  var toast = EFM.toast, api = EFM.api;

  /* ---------------- 부품 목록 ---------------- */
  function renderParts() {
    var tbody = $('#partsTableBody');
    var q = norm(state.search);
    var list = state.parts.filter(function (p) {
      if (state.f.partEquip && p.equipment_id !== Number(state.f.partEquip)) return false;
      if (state.f.partLow && !p.low) return false;
      if (q && !EFM.partMatches(p, q)) return false;
      return true;
    });
    $('#partsCountLabel').textContent = (list.length === state.parts.length) ? ('전체 ' + state.parts.length + '종') : ('표시 ' + list.length + ' / 전체 ' + state.parts.length + '종');
    if (!list.length) {
      if (!state.parts.length) {
        tbody.innerHTML = EFM.emptyRow(9, '<div class="empty-msg"><div class="empty-ico">🔩</div>등록된 부품이 없습니다.<div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-add-part>➕ 부품 추가</button><button type="button" class="btn btn-sm" data-load-sample>샘플 데이터 넣기</button></div></div>');
      } else {
        tbody.innerHTML = EFM.emptyRow(9, '<div class="empty-msg">조건에 맞는 부품이 없습니다.<div class="empty-actions"><button type="button" class="btn btn-sm" data-reset-part-filters>필터 초기화</button></div></div>');
      }
      return;
    }
    tbody.innerHTML = list.map(function (p) {
      return '<tr data-id="' + p.id + '">' +
        '<td><div class="cell-strong">' + esc(p.name) + '</div>' + (p.notes ? '<div class="cell-sub">' + esc(p.notes) + '</div>' : '') + '</td>' +
        '<td>' + (esc(p.category) || '-') + '</td>' +
        '<td>' + (esc(p.spec) || '-') + '</td>' +
        '<td>' + (p.equipment_id ? '<button type="button" class="link-btn" data-goto-equip="' + p.equipment_id + '">' + esc(p.equipment_name || '#' + p.equipment_id) + '</button>' : '<span class="muted">공용</span>') + '</td>' +
        '<td class="num">' + fmtNum(p.installed_qty) + '</td>' +
        '<td class="num"><span class="stock-pill ' + (p.low ? 'low' : 'ok') + '" title="' + (p.low ? '최소 재고 이하 — 부족' : '재고 여유') + '">' + fmtNum(p.stock_qty) + '</span></td>' +
        '<td class="num">' + fmtNum(p.min_stock) + '</td>' +
        '<td>' + (esc(p.location) || '-') + '</td>' +
        '<td class="actions-cell">' +
          '<button type="button" class="icon-btn" data-part-dec="' + p.id + '" title="1개 출고">−</button>' +
          '<button type="button" class="icon-btn" data-part-inc="' + p.id + '" title="1개 입고">＋</button>' +
          '<button type="button" class="btn btn-sm" data-part-adjust="' + p.id + '">조정</button>' +
          '<button type="button" class="btn btn-sm" data-part-edit="' + p.id + '">수정</button>' +
          '<button type="button" class="btn btn-sm btn-danger" data-part-del="' + p.id + '">삭제</button>' +
        '</td></tr>';
    }).join('');
  }

  /* ---------------- 부품 추가/수정 모달 ---------------- */
  function openPartModal(id, preset) {
    var p0 = id ? state.parts.find(function (x) { return x.id === id; }) : null;
    var pre = preset || {};
    function get(k, def) {
      if (p0) return p0[k] == null ? '' : p0[k];
      return pre[k] != null ? pre[k] : (def != null ? def : '');
    }
    var cats = Array.from(new Set(['차단기', '접촉기', '계전기', '퓨즈', '계측기', '보호장치', '표시등', '전선', '소모품', '부속품'].concat(state.parts.map(function (p) { return p.category; }).filter(Boolean))));
    var curEq = get('equipment_id', '');
    var eqOpts = '<option value="">— 공용 / 미지정 —</option>';
    EFM.treeOrder(state.equipment).forEach(function (o) {
      var x = o.e;
      eqOpts += '<option value="' + x.id + '"' + (String(curEq) === String(x.id) ? ' selected' : '') + '>' + '　'.repeat(o.depth) + esc(x.name) + (x.code ? ' (' + esc(x.code) + ')' : '') + '</option>';
    });
    var datalist = '<datalist id="partCatList">' + cats.map(function (c) { return '<option value="' + esc(c) + '"></option>'; }).join('') + '</datalist>';

    EFM.openModal(id ? '부품 수정' : '부품 추가',
      '<form id="modalForm" novalidate autocomplete="off">' + datalist +
        '<div class="form-error hidden" id="formError"></div>' +
        '<div class="form-grid">' +
          '<div class="field"><label for="partName">부품명 <span class="req">*</span></label><input id="partName" type="text" maxlength="120" placeholder="예) MCCB 3P 50A" value="' + esc(get('name')) + '"></div>' +
          '<div class="field"><label for="partCat">구분</label><input id="partCat" type="text" maxlength="40" list="partCatList" placeholder="예) 차단기" value="' + esc(get('category')) + '"></div>' +
          '<div class="field"><label for="partSpec">규격</label><input id="partSpec" type="text" maxlength="200" placeholder="예) 정격 50A / 18kA / 3극" value="' + esc(get('spec')) + '"></div>' +
          '<div class="field"><label for="partEquip">연결 설비</label><select id="partEquip">' + eqOpts + '</select></div>' +
          '<div class="field"><label for="partInstalled">설치 수량</label><input id="partInstalled" type="number" min="0" step="1" value="' + esc(get('installed_qty', 0)) + '"></div>' +
          '<div class="field"><label for="partStock">재고 수량</label><input id="partStock" type="number" min="0" step="1" value="' + esc(get('stock_qty', 0)) + '"></div>' +
          '<div class="field"><label for="partMin">최소 재고 (이하이면 부족 표시)</label><input id="partMin" type="number" min="0" step="1" value="' + esc(get('min_stock', 0)) + '"></div>' +
          '<div class="field"><label for="partLoc">보관 위치</label><input id="partLoc" type="text" maxlength="120" placeholder="예) 자재실 A-2" value="' + esc(get('location')) + '"></div>' +
          '<div class="field full"><label for="partNotes">비고</label><textarea id="partNotes" rows="2" maxlength="2000" placeholder="구매처, 대체품, 사용 메모">' + esc(get('notes')) + '</textarea></div>' +
        '</div>' +
        '<div class="modal-actions"><button type="button" class="btn" data-close>취소</button><button type="submit" class="btn btn-primary" id="modalSubmit">' + (id ? '수정 저장' : '부품 추가') + '</button></div>' +
      '</form>', { wide: true });

    $('#modalForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var name = $('#partName').value.trim();
      if (!name) { EFM.setFormError('부품명을 입력하세요.'); $('#partName').focus(); return; }
      var nums = [['#partInstalled', '설치 수량'], ['#partStock', '재고 수량'], ['#partMin', '최소 재고']];
      var parsed = {};
      for (var i = 0; i < nums.length; i++) {
        var v = $(nums[i][0]).value.trim();
        if (v === '' || !/^\d+$/.test(v)) { EFM.setFormError(nums[i][1] + '은(는) 0 이상의 정수로 입력하세요.'); $(nums[i][0]).focus(); return; }
        parsed[nums[i][0]] = Number(v);
      }
      var body = {
        name: name, category: $('#partCat').value.trim(), spec: $('#partSpec').value.trim(),
        equipment_id: $('#partEquip').value ? Number($('#partEquip').value) : null,
        installed_qty: parsed['#partInstalled'], stock_qty: parsed['#partStock'], min_stock: parsed['#partMin'],
        location: $('#partLoc').value.trim(), notes: $('#partNotes').value.trim()
      };
      var btn = $('#modalSubmit'); btn.disabled = true;
      var req = id ? api('/api/parts/' + id, { method: 'PUT', body: body }) : api('/api/parts', { method: 'POST', body: body });
      req.then(function (saved) {
        EFM.closeModal();
        toast(id ? '부품 정보가 수정되었습니다.' : "'" + saved.name + "' 부품이 추가되었습니다.");
        return EFM.refreshAll();
      }).catch(function (err) { EFM.setFormError(err.message); btn.disabled = false; });
    });
  }

  /* ---------------- 재고 조정 모달 ---------------- */
  function openAdjustModal(id) {
    var p = state.parts.find(function (x) { return x.id === id; }); if (!p) return;
    var quicks = [-10, -5, -1, 1, 5, 10].map(function (q) {
      return '<button type="button" class="btn btn-sm" data-quick="' + q + '">' + (q > 0 ? '+' + q : q) + '</button>';
    }).join('');
    EFM.openModal('재고 수량 조정',
      '<form id="modalForm" novalidate autocomplete="off">' +
        '<div class="adjust-head"><div class="adjust-name">' + esc(p.name) + '</div><div class="muted">' + (esc(p.spec) || '규격 없음') + ' · 현재 재고 <b class="mono">' + fmtNum(p.stock_qty) + '</b>개</div></div>' +
        '<div class="form-error hidden" id="formError"></div>' +
        '<div class="field"><label for="adjDelta">변경 수량 (양수 = 입고, 음수 = 출고)</label>' +
          '<div class="adjust-row"><input id="adjDelta" type="number" step="1" value="1"><div class="quick-btns">' + quicks + '</div></div>' +
        '</div>' +
        '<div class="adjust-preview" id="adjPreview"></div>' +
        '<div class="modal-actions"><button type="button" class="btn" data-close>취소</button><button type="submit" class="btn btn-primary" id="modalSubmit">적용</button></div>' +
      '</form>', { small: true });

    var deltaInput = $('#adjDelta'), preview = $('#adjPreview'), submitBtn = $('#modalSubmit');
    function update() {
      var d = parseInt(deltaInput.value, 10);
      if (isNaN(d)) d = 0;
      var after = p.stock_qty + d;
      if (d === 0) { preview.textContent = '변경 수량을 입력하세요.'; preview.className = 'adjust-preview'; submitBtn.disabled = true; return; }
      if (after < 0) { preview.textContent = '출고 불가: 현재 재고 ' + p.stock_qty + '개보다 많이 출고할 수 없습니다.'; preview.className = 'adjust-preview err'; submitBtn.disabled = true; return; }
      preview.textContent = '조정 후 재고: ' + fmtNum(p.stock_qty) + '개 → ' + fmtNum(after) + '개 (' + (d > 0 ? '+' : '') + d + ')';
      preview.className = 'adjust-preview ok'; submitBtn.disabled = false;
    }
    deltaInput.addEventListener('input', update);
    $$('#modalBody [data-quick]').forEach(function (b) {
      b.addEventListener('click', function () {
        var cur = parseInt(deltaInput.value, 10) || 0;
        deltaInput.value = cur + Number(b.dataset.quick);
        update();
      });
    });
    update();

    $('#modalForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var d = parseInt(deltaInput.value, 10) || 0;
      if (d === 0) { EFM.setFormError('변경 수량을 입력하세요.'); return; }
      submitBtn.disabled = true;
      api('/api/parts/' + id + '/adjust', { method: 'POST', body: { delta: d } }).then(function (res) {
        EFM.closeModal();
        toast(res.name + ' 재고: ' + fmtNum(res.stock_qty - d) + ' → ' + fmtNum(res.stock_qty) + '개');
        return EFM.refreshAll(true);
      }).catch(function (err) { EFM.setFormError(err.message); submitBtn.disabled = false; });
    });
  }

  function adjustPartQuick(id, delta) {
    api('/api/parts/' + id + '/adjust', { method: 'POST', body: { delta: delta } }).then(function (res) {
      toast(res.name + ' 재고: ' + fmtNum(res.stock_qty - delta) + ' → ' + fmtNum(res.stock_qty) + '개');
      return EFM.refreshAll(true);
    }).catch(function (err) { toast(err.message, 'err'); });
  }

  function confirmDeletePart(id) {
    var p = state.parts.find(function (x) { return x.id === id; }); if (!p) return;
    EFM.openConfirm({
      title: '부품 삭제',
      message: '<b>' + esc(p.name) + '</b>' + (p.spec ? ' (' + esc(p.spec) + ')' : '') + ' 부품을 삭제할까요?<br>이 부품을 사용한 유지보수 이력은 남지만 부품 연결은 해제됩니다.',
      confirmLabel: '삭제', danger: true,
      onConfirm: function () {
        return api('/api/parts/' + id, { method: 'DELETE' }).then(function () {
          toast('부품이 삭제되었습니다.');
          return EFM.refreshAll();
        });
      }
    });
  }

  EFM.renderParts = renderParts;
  EFM.openPartModal = openPartModal;
  EFM.openAdjustModal = openAdjustModal;
  EFM.adjustPartQuick = adjustPartQuick;
  EFM.confirmDeletePart = confirmDeletePart;
})(window.EFM);
