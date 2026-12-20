/* =====================================================================
   전기 설비 관리 시스템 v1.2 — equipment.js
   설비 트리(모두 펼치기/접기 포함) · 상세 패널 · 설비 추가/수정/삭제 모달 ·
   설비 분류 관리(🏷️ 설비 분류) · 필터 선택 목록
   ===================================================================== */
(function (EFM) {
  'use strict';

  var state = EFM.state;
  var $ = EFM.$, $$ = EFM.$$, esc = EFM.esc, norm = EFM.norm;
  var toast = EFM.toast, api = EFM.api;

  /* ---------------- 필터 선택 목록 ---------------- */
  function renderFilterOptions() {
    var cats = EFM.getCategories();
    var catOpts = [{ value: '', label: '전체 구분' }];
    cats.forEach(function (c) { catOpts.push({ value: c, label: c }); });
    /* 목록에 없는 기존 자료의 구분도 필터에서 선택할 수 있게 뒤에 붙인다 */
    var extra = [];
    var info = state.categoryInfo;
    if (info && info.other_in_use) extra = Object.keys(info.other_in_use);
    state.equipment.forEach(function (e) {
      if (e.category && cats.indexOf(e.category) === -1 && extra.indexOf(e.category) === -1) extra.push(e.category);
    });
    extra.forEach(function (c) { catOpts.push({ value: c, label: c + ' (목록 외)' }); });

    state.f.cat = EFM.fillSelect($('#fCat'), catOpts, state.f.cat);
    state.f.status = EFM.fillSelect($('#fStatus'), [{ value: '', label: '전체 상태' }].concat(EFM.STATUSES.map(function (s) { return { value: s, label: s }; })), state.f.status);
    var ordered = EFM.treeOrder(state.equipment);
    state.f.partEquip = EFM.fillSelect($('#fPartEquip'), [{ value: '', label: '전체 설비' }].concat(ordered.map(function (o) {
      return { value: String(o.e.id), label: '　'.repeat(o.depth) + o.e.name + (o.e.code ? ' (' + o.e.code + ')' : '') };
    })), state.f.partEquip);
    state.f.logEquip = EFM.fillSelect($('#fLogEquip'), [{ value: '', label: '전체 설비' }, { value: '0', label: '공통 / 미지정' }].concat(ordered.map(function (o) {
      return { value: String(o.e.id), label: '　'.repeat(o.depth) + o.e.name + (o.e.code ? ' (' + o.e.code + ')' : '') };
    })), state.f.logEquip);
    state.f.logType = EFM.fillSelect($('#fLogType'), [{ value: '', label: '전체 구분' }].concat(EFM.WORK_TYPES.map(function (t) { return { value: t, label: t }; })), state.f.logType);
  }

  /* ---------------- 설비 트리 ---------------- */
  /* v1.3 — 현재 표시 중인 기본 항목 + 사용자 항목으로 트리 열을 동적으로 만든다 */
  function treeColumns() {
    var cols = [
      { key: 'name', label: '설비명', cell: 'name' },
      { key: 'code', label: '코드', cell: 'code' },
      { key: 'category', label: '구분', cell: 'category' },
      { key: 'status', label: '상태', cell: 'status' }
    ];
    var byKey = {};
    EFM.builtinFields().forEach(function (f) { byKey[f.key] = f; });
    EFM.TREE_BUILTIN_ORDER.forEach(function (key) {
      var f = byKey[key];
      if (!f || f.visible === false) return;
      cols.push({ key: key, label: f.label, cell: 'builtin' });
    });
    EFM.visibleCustomFields().forEach(function (f) {
      cols.push({ key: 'cf::' + f.key, label: f.label, cell: 'custom', cfield: f });
    });
    return cols;
  }

  function renderTreeHead(cols) {
    var head = $('#equipTableHead');
    if (!head) return;
    head.innerHTML = cols.map(function (c) { return '<th>' + esc(c.label) + '</th>'; }).join('');
  }

  function equipRowHtml(e, depth, hasKids, expanded, dim, cols) {
    var nextVisible = EFM.builtinVisible('next_inspection');
    var ni = nextVisible ? EFM.inspectionInfo(e.next_inspection) : { cls: '', text: '-' };
    var cells = [
      '<td><div class="tree-cell" style="padding-left:' + (depth * 22) + 'px">' +
        (hasKids ? '<button type="button" class="tree-toggle" data-toggle="' + e.id + '" title="' + (expanded ? '접기' : '펼치기') + '">' + (expanded ? '▾' : '▸') + '</button>' : '<span class="tree-leaf"></span>') +
        '<span class="equip-name">' + esc(e.name) + '</span></div></td>'
    ];
    for (var i = 1; i < cols.length; i++) {
      var c = cols[i];
      if (c.cell === 'code') cells.push('<td class="mono">' + (esc(e.code) || '-') + '</td>');
      else if (c.cell === 'category') cells.push('<td>' + esc(e.category) + '</td>');
      else if (c.cell === 'status') cells.push('<td>' + EFM.statusBadge(e.status) + '</td>');
      else if (c.key === 'next_inspection') cells.push('<td class="mono ' + ni.cls + '">' + ni.text + '</td>');
      else if (c.key === 'last_inspected') cells.push('<td class="mono">' + (esc(e.last_inspected) || '-') + '</td>');
      else if (c.cell === 'custom') cells.push('<td>' + (esc((e.custom_fields || {})[c.cfield.key]) || '-') + '</td>');
      else cells.push('<td class="mono">' + (esc(e[c.key]) || '-') + '</td>');
    }
    return '<tr class="equip-row' + (state.selectedId === e.id ? ' selected' : '') + (dim ? ' dim' : '') + '" data-id="' + e.id + '">' +
      cells.join('') + '</tr>';
  }

  function parentIdSet() {
    var all = state.equipment;
    var byId = new Set(all.map(function (e) { return e.id; }));
    var parents = new Set();
    all.forEach(function (e) { if (e.parent_id != null && byId.has(e.parent_id)) parents.add(e.parent_id); });
    return parents;
  }

  function renderTree() {
    var tbody = $('#equipTableBody');
    var cols = treeColumns();
    renderTreeHead(cols);
    var colCount = cols.length;
    var all = state.equipment;
    var byId = new Map(all.map(function (e) { return [e.id, e]; }));
    var byParent = new Map();
    all.forEach(function (e) {
      var pid = (e.parent_id != null && byId.has(e.parent_id)) ? e.parent_id : 'root';
      if (!byParent.has(pid)) byParent.set(pid, []);
      byParent.get(pid).push(e);
    });
    var q = norm(state.search), fCat = state.f.cat, fStatus = state.f.status;
    var filtering = !!(q || fCat || fStatus);
    var matched = new Set(), visible = new Set();
    if (filtering) {
      all.forEach(function (e) {
        if (fCat && e.category !== fCat) return;
        if (fStatus && e.status !== fStatus) return;
        if (q && !EFM.equipMatches(e, q)) return;
        matched.add(e.id); visible.add(e.id);
      });
      matched.forEach(function (id) {
        var p = byId.get(id) ? byId.get(id).parent_id : null;
        while (p != null && byId.has(p)) { visible.add(p); state.expanded.add(p); p = byId.get(p).parent_id; }
      });
    }
    var rows = [];
    function walk(pid, depth) {
      var list = byParent.get(pid === null ? 'root' : pid) || [];
      list.forEach(function (e) {
        if (filtering && !visible.has(e.id)) return;
        var kids = byParent.get(e.id) || [];
        var hasKids = kids.length > 0;
        var expanded = hasKids && state.expanded.has(e.id);
        rows.push(equipRowHtml(e, depth, hasKids, expanded, filtering && !matched.has(e.id), cols));
        if (expanded) walk(e.id, depth + 1);
      });
    }
    walk(null, 0);

    if (!rows.length) {
      if (!all.length) {
        tbody.innerHTML = EFM.emptyRow(colCount, '<div class="empty-msg"><div class="empty-ico">⚡</div>등록된 설비가 없습니다.<br><span class="muted">새 설비를 추가하거나, 샘플 데이터로 먼저 사용해 보세요.</span><div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-add-equip>➕ 설비 추가</button><button type="button" class="btn btn-sm" data-load-sample>샘플 데이터 넣기</button></div></div>');
      } else {
        tbody.innerHTML = EFM.emptyRow(colCount, '<div class="empty-msg">조건에 맞는 설비가 없습니다.<div class="empty-actions"><button type="button" class="btn btn-sm" data-reset-filters>필터 초기화</button></div></div>');
      }
    } else {
      tbody.innerHTML = rows.join('');
    }
    $('#equipCountLabel').textContent = filtering ? ('표시 ' + rows.length + ' / 전체 ' + all.length + '대') : ('전체 ' + all.length + '대');

    /* v1.2 — [모두 펼치기] [모두 접기] 버튼 상태 갱신 */
    var parents = parentIdSet();
    var anyExpanded = false;
    parents.forEach(function (id) { if (state.expanded.has(id)) anyExpanded = true; });
    var expandBtn = $('#expandAllBtn'), collapseBtn = $('#collapseAllBtn');
    if (expandBtn) expandBtn.disabled = parents.size === 0;
    if (collapseBtn) collapseBtn.disabled = !anyExpanded;
  }

  /* v1.2 — 위쪽 [모두 펼치기] / [모두 접기] 버튼 */
  function expandAll() {
    parentIdSet().forEach(function (id) { state.expanded.add(id); });
    state.expandedInit = true;
    renderTree();
  }
  function collapseAll() {
    state.expanded.clear();
    state.expandedInit = true;   /* 30초 자동 새로고침 때 다시 펼쳐지지 않게 */
    renderTree();
  }

  function selectEquip(id) {
    var e = state.equipment.find(function (x) { return x.id === id; });
    if (!e) return;
    state.selectedId = id; state.detailOpen = true;
    var byId = new Map(state.equipment.map(function (x) { return [x.id, x]; }));
    var p = e.parent_id;
    while (p != null && byId.has(p)) { state.expanded.add(p); p = byId.get(p).parent_id; }
    renderTree();
    renderDetail();
  }

  /* ---------------- 상세 패널 ---------------- */
  function detailPlaceholderHtml() {
    return '<div class="detail-empty"><div class="detail-empty-ico">⚡</div><div class="detail-empty-title">설비를 선택하세요</div>' +
      '<div class="detail-empty-sub">왼쪽 설비 트리에서 설비를 클릭하면<br>기본 정보, 부속 부품, 유지보수 이력이<br>여기에 표시됩니다.</div></div>';
  }

  function renderDetail() {
    var panel = $('#detailPanel');
    var e = state.equipment.find(function (x) { return x.id === state.selectedId; });
    var open = !!(e && state.detailOpen);
    panel.classList.toggle('open', open);
    var bd = $('#drawerBackdrop');
    if (bd) bd.classList.toggle('show', open && EFM.isMobile());
    if (!e) { panel.innerHTML = detailPlaceholderHtml(); return; }

    var parts = state.parts.filter(function (p) { return p.equipment_id === e.id; });
    var logs = state.logs.filter(function (l) { return l.equipment_id === e.id; });
    var kids = state.equipment.filter(function (x) { return x.parent_id === e.id; });
    var nextVisible = EFM.builtinVisible('next_inspection');
    var ni = nextVisible ? EFM.inspectionInfo(e.next_inspection) : { cls: '', text: '-' };
    var alertHtml = '';
    var d = nextVisible ? EFM.daysFromToday(e.next_inspection) : null;
    if (e.status === '고장') alertHtml = '<div class="detail-alert bad">🚨 고장 상태 — 수리를 기록하고 상태를 갱신하세요.</div>';
    else if (e.status === '점검필요') alertHtml = '<div class="detail-alert' + (d != null && d <= 0 ? ' bad' : '') + '">⚠️ 점검 필요' + (d != null && d < 0 ? ' · 점검 기한 ' + (-d) + '일 경과' : (d === 0 ? ' · 오늘이 점검 기한' : '')) + '</div>';
    else if (d != null && d < 0) alertHtml = '<div class="detail-alert">⚠️ 점검 기한이 ' + (-d) + '일 지났습니다.</div>';
    else if (d != null && d <= 14) alertHtml = '<div class="detail-alert">⏰ 차기 점검일이 ' + (d === 0 ? '오늘' : d + '일 남았습니다') + '.</div>';

    var parentHtml = (e.parent_id != null && e.parent_name)
      ? '<button type="button" class="link-btn" data-action="goto-equip" data-id="' + e.parent_id + '">' + esc(e.parent_name) + '</button>'
      : '<span class="muted">최상위</span>';

    /* v1.3 — 표시(visible) 중인 기본 항목 + 사용자 항목만 기본 정보에 표시 */
    var infoCells = '<div><dt>상위 설비</dt><dd>' + parentHtml + '</dd></div>' +
      '<div><dt>하위 설비</dt><dd>' + kids.length + '개</dd></div>';
    EFM.visibleBuiltinFields().forEach(function (f) {
      if (f.key === 'notes') return;
      var dd;
      if (f.key === 'next_inspection') dd = '<dd class="mono ' + ni.cls + '">' + ni.text + '</dd>';
      else if (f.key === 'last_inspected') dd = '<dd class="mono">' + (esc(e.last_inspected) || '-') + '</dd>';
      else if (f.key === 'voltage' || f.key === 'capacity' || f.key === 'current_rating') dd = '<dd class="mono">' + (esc(e[f.key]) || '-') + '</dd>';
      else dd = '<dd>' + (esc(e[f.key]) || '-') + '</dd>';
      infoCells += '<div><dt>' + esc(f.label) + '</dt>' + dd + '</div>';
    });
    var customVals = e.custom_fields || {};
    EFM.visibleCustomFields().forEach(function (f) {
      var v = customVals[f.key];
      var cls = (f.type === 'number' || f.type === 'date') ? 'mono' : '';
      infoCells += '<div><dt>' + esc(f.label) + '</dt><dd class="' + cls + '">' + (esc(v) || '-') + '</dd></div>';
    });
    var notesHtml = (EFM.builtinVisible('notes') && e.notes)
      ? '<div class="notes-box"><span>' + esc(EFM.builtinLabel('notes', '비고')) + '</span><p>' + esc(e.notes) + '</p></div>'
      : '';

    var partsHtml = parts.length ? parts.map(function (p) {
      return '<div class="mini-item"><div><div class="mini-name">' + esc(p.name) + '</div><div class="mini-sub">' + (esc(p.spec) || '규격 없음') + ' · 설치 ' + p.installed_qty + '개</div></div>' +
        '<span class="stock-pill ' + (p.low ? 'low' : 'ok') + '">재고 ' + p.stock_qty + '</span></div>';
    }).join('') : '<div class="empty-mini">연결된 부품이 없습니다. [부품 추가]로 등록하세요.</div>';

    var logsHtml = logs.length ? logs.map(function (l) {
      return '<div class="log-item"><div class="log-top">' + EFM.workBadge(l.work_type) + '<b class="mono">' + esc(l.work_date) + '</b>' + (l.worker ? '<span>· ' + esc(l.worker) + '</span>' : '') + '</div>' +
        '<div class="mini-desc">' + esc(l.description) + '</div>' +
        (l.part_name ? '<div class="mini-sub">사용 부품: ' + esc(l.part_name) + ' × ' + l.part_qty_used + '개</div>' : '') + '</div>';
    }).join('') : '<div class="empty-mini">기록된 이력이 없습니다. [유지보수 기록]으로 남겨 보세요.</div>';

    panel.innerHTML =
      '<div class="detail-head">' +
        '<div class="detail-title-row">' +
          '<div><div class="detail-cat">' + EFM.catIcon(e.category) + ' ' + esc(e.category) + (e.code ? ' · <span class="mono">' + esc(e.code) + '</span>' : '') + '</div>' +
          '<h2 class="detail-name">' + esc(e.name) + '</h2></div>' +
          '<div class="detail-head-right">' + EFM.statusBadge(e.status) + '<button type="button" class="icon-btn detail-close" data-action="close-detail" title="닫기">✕</button></div>' +
        '</div>' +
        '<div class="detail-actions">' +
          '<button type="button" class="btn btn-primary btn-sm" data-action="edit-equip">✏️ 수정</button>' +
          '<button type="button" class="btn btn-sm" data-action="add-child">➕ 하위 설비</button>' +
          '<button type="button" class="btn btn-sm" data-action="add-log">🛠 유지보수 기록</button>' +
          '<button type="button" class="btn btn-sm" data-action="add-part">🔩 부품 추가</button>' +
          '<button type="button" class="btn btn-sm btn-danger" data-action="delete-equip">🗑 삭제</button>' +
        '</div>' + alertHtml +
      '</div>' +
      '<div class="detail-section"><h3>기본 정보</h3><dl class="info-grid">' + infoCells + '</dl>' + notesHtml + '</div>' +
      '<div class="detail-section"><h3>부속 부품 <span class="muted">' + parts.length + '</span></h3>' + partsHtml + '</div>' +
      '<div class="detail-section"><h3>유지보수 이력 <span class="muted">' + logs.length + '</span></h3>' + logsHtml + '</div>';
  }

  /* ---------------- 설비 분류 관리 (v1.2) ---------------- */
  function applyCategoryInfo(info) {
    if (!info) return;
    state.categoryInfo = info;
    if (info.categories) state.categories = info.categories.slice();
    if (state.settings && info.categories) state.settings.categories = info.categories.slice();
  }

  function requestAddCategory(name) {
    var cats = EFM.getCategories();
    return api('/api/categories', { method: 'PUT', body: { categories: cats.concat([name]) } });
  }
  function requestRemoveCategory(name) {
    var cats = EFM.getCategories().filter(function (c) { return c !== name; });
    return api('/api/categories', { method: 'PUT', body: { categories: cats } });
  }

  function catOptionsHtml(cats, curCat) {
    return cats.map(function (c) {
      return '<option value="' + esc(c) + '"' + (c === curCat ? ' selected' : '') + '>' + esc(c) + '</option>';
    }).join('');
  }

  function renderCategoryModal(info) {
    var cats = info.categories || [];
    var usage = info.usage || {};
    var defaults = info.default_categories || [];
    var protectedCats = info.protected || [];

    var rows = cats.map(function (c) {
      var n = usage[c] || 0;
      var isDef = defaults.indexOf(c) !== -1;
      var isProt = protectedCats.indexOf(c) !== -1;
      var blocked = isProt || n > 0;
      var title = isProt ? "기본 분류 '" + c + "'은(는) 삭제할 수 없습니다."
        : (n > 0 ? '설비 ' + n + '대에서 사용 중이라 삭제할 수 없습니다.' : '분류 삭제');
      return '<div class="cat-item">' +
        '<span class="cat-ico">' + EFM.catIcon(c) + '</span>' +
        '<span class="cat-name">' + esc(c) + '</span>' +
        '<span class="cat-tag' + (isDef ? '' : ' custom') + '">' + (isDef ? '기본' : '사용자') + '</span>' +
        '<span class="cat-use">' + (n > 0 ? '설비 ' + n + '대' : '사용 안 함') + '</span>' +
        '<button type="button" class="btn btn-sm' + (blocked ? '' : ' btn-danger') + '" data-cat-remove="' + esc(c) + '"' + (blocked ? ' disabled' : '') + ' title="' + esc(title) + '">삭제</button>' +
      '</div>';
    }).join('');

    var others = Object.keys(info.other_in_use || {});
    var otherHtml = '';
    if (others.length) {
      otherHtml = '<div class="cat-other-title">목록에 없는 기존 구분 <span class="muted">(설비 자료에 이미 쓰이고 있는 구분입니다)</span></div>' +
        others.map(function (c) {
          var n = info.other_in_use[c] || 0;
          return '<div class="cat-item other">' +
            '<span class="cat-ico">' + EFM.catIcon(c) + '</span>' +
            '<span class="cat-name">' + esc(c) + '</span>' +
            '<span class="cat-tag warn">목록에 없음</span>' +
            '<span class="cat-use">설비 ' + n + '대</span>' +
            '<button type="button" class="btn btn-sm" data-cat-adopt="' + esc(c) + '" title="분류 목록에 추가">＋ 목록에 추가</button>' +
          '</div>';
        }).join('');
    }

    var body =
      '<p class="modal-desc">설비의 <b>구분(분류)</b>를 추가하거나 삭제합니다. 여기서 바꾼 목록은 <b>설비 추가·수정의 구분 선택</b>, <b>설비 트리 구분 필터</b>, <b>일괄 가져오기 AI 프롬프트</b>에 바로 반영됩니다.</p>' +
      '<div class="form-error hidden" id="formError"></div>' +
      '<div class="cat-list" id="catList">' + rows + '</div>' + otherHtml +
      '<form id="catAddForm" novalidate autocomplete="off">' +
        '<div class="field"><label for="catNewName">새 설비 분류 추가</label>' +
          '<div class="cat-add-row"><input id="catNewName" type="text" maxlength="40" placeholder="예) 축전지반, 정류기, 태양광"><button type="submit" class="btn btn-primary" id="catAddSubmit">➕ 분류 추가</button></div>' +
          '<div class="hint">현재 <b id="catCount">' + cats.length + '</b>개 분류 · 40자 이하 · <b>설비에서 사용 중인 분류</b>와 기본 분류 <b>기타</b>는 삭제할 수 없습니다.</div>' +
        '</div>' +
      '</form>' +
      '<div class="modal-actions"><button type="button" class="btn" data-close>닫기</button></div>';

    EFM.openModal('🏷️ 설비 분류 관리', body);

    var input = $('#catNewName'), submitBtn = $('#catAddSubmit');

    function afterChange(msg) {
      renderCategoryModal(state.categoryInfo);
      toast(msg);
      if (EFM.renderAll) EFM.renderAll();
      try { $('#catNewName').focus(); } catch (e) {}
    }

    $('#catAddForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var name = input.value.trim();
      if (!name) { EFM.setFormError('새 분류 이름을 입력하세요.'); input.focus(); return; }
      if (name.length > 40) { EFM.setFormError('분류 이름은 40자 이하로 입력하세요.'); input.focus(); return; }
      if (EFM.getCategories().indexOf(name) !== -1) { EFM.setFormError("'" + name + "' 분류는 이미 있습니다."); input.focus(); return; }
      submitBtn.disabled = true;
      requestAddCategory(name).then(function (res) {
        applyCategoryInfo(res);
        afterChange("'" + name + "' 분류가 추가되었습니다.");
      }).catch(function (err) { submitBtn.disabled = false; EFM.setFormError(err.message); });
    });

    $$('#catList [data-cat-remove]').forEach(function (b) {
      b.addEventListener('click', function () {
        var name = b.getAttribute('data-cat-remove');
        b.disabled = true;
        requestRemoveCategory(name).then(function (res) {
          applyCategoryInfo(res);
          afterChange("'" + name + "' 분류를 삭제했습니다.");
        }).catch(function (err) { b.disabled = false; toast(err.message, 'err'); });
      });
    });

    $$('#catList [data-cat-adopt]').forEach(function (b) {
      b.addEventListener('click', function () {
        var name = b.getAttribute('data-cat-adopt');
        b.disabled = true;
        requestAddCategory(name).then(function (res) {
          applyCategoryInfo(res);
          afterChange("'" + name + "' 분류를 목록에 추가했습니다.");
        }).catch(function (err) { b.disabled = false; toast(err.message, 'err'); });
      });
    });
  }

  function openCategoryModal() {
    if (!EFM.ensureEditable()) return;
    EFM.refreshCategories().then(function (info) {
      applyCategoryInfo(info);
      renderCategoryModal(info);
    }).catch(function (err) { toast(err.message, 'err'); });
  }

  /* ---------------- 설비 추가/수정 모달 ---------------- */
  function openEquipModal(id, preset) {
    var e = id ? state.equipment.find(function (x) { return x.id === id; }) : null;
    var p = preset || {};
    function get(k, def) {
      if (p && Object.prototype.hasOwnProperty.call(p, k)) return p[k] == null ? '' : p[k];
      if (e) return e[k] == null ? '' : e[k];
      return p[k] != null ? p[k] : (def != null ? def : '');
    }
    /* v1.3 — 설비 항목 설정 동적 반영 도우미 */
    var cfValues = (p && p.custom_fields && typeof p.custom_fields === 'object') ? p.custom_fields : ((e && e.custom_fields) || {});
    function cfVal(k) { return cfValues[k] == null ? '' : cfValues[k]; }
    var bMap = {};
    EFM.builtinFields().forEach(function (f) { bMap[f.key] = f; });
    function bVis(k) { var f = bMap[k]; return !f || f.visible !== false; }
    function bLabel(k, def) { var f = bMap[k]; return (f && f.label) || def || k; }
    function builtinFieldHtml(key) {
      if (!bVis(key)) return '';
      if (key === 'location') return '<div class="field full"><label for="eqLoc">' + esc(bLabel('location', '설치 위치')) + '</label><input id="eqLoc" type="text" maxlength="200" placeholder="예) 본관 지하 1층 전기실" value="' + esc(get('location')) + '"></div>';
      if (key === 'voltage') return '<div class="field"><label for="eqVolt">' + esc(bLabel('voltage', '전압')) + '</label><input id="eqVolt" type="text" maxlength="60" placeholder="예) 380/220 V" value="' + esc(get('voltage')) + '"></div>';
      if (key === 'capacity') return '<div class="field"><label for="eqCap">' + esc(bLabel('capacity', '용량')) + '</label><input id="eqCap" type="text" maxlength="60" placeholder="예) 1,000 kVA" value="' + esc(get('capacity')) + '"></div>';
      if (key === 'current_rating') return '<div class="field"><label for="eqCur">' + esc(bLabel('current_rating', '정격전류')) + '</label><input id="eqCur" type="text" maxlength="60" placeholder="예) 1,200 A" value="' + esc(get('current_rating')) + '"></div>';
      if (key === 'last_inspected') return '<div class="field"><label for="eqLast">' + esc(bLabel('last_inspected', '최근 점검일')) + '</label><input id="eqLast" type="date" value="' + esc(get('last_inspected')) + '"></div>';
      if (key === 'next_inspection') return '<div class="field"><label for="eqNext">' + esc(bLabel('next_inspection', '차기 점검일')) + '</label><input id="eqNext" type="date" value="' + esc(get('next_inspection')) + '"></div>';
      if (key === 'notes') return '<div class="field full"><label for="eqNotes">' + esc(bLabel('notes', '비고')) + '</label><textarea id="eqNotes" rows="3" maxlength="2000" placeholder="설비 상태, 특이사항, 이력 메모">' + esc(get('notes')) + '</textarea></div>';
      return '';
    }
    function customFieldHtml(f) {
      var fid = 'eqCf_' + f.key;
      var v = cfVal(f.key);
      var inputHtml;
      if (f.type === 'select') {
        var opts = (f.options || []).slice();
        if (v !== '' && opts.indexOf(v) === -1) opts.push(v);
        inputHtml = '<select id="' + fid + '" data-custom-field="' + esc(f.key) + '"><option value="">— 선택 —</option>' + opts.map(function (o) { return '<option value="' + esc(o) + '"' + (String(o) === String(v) ? ' selected' : '') + '>' + esc(o) + '</option>'; }).join('') + '</select>';
      } else if (f.type === 'number') {
        inputHtml = '<input id="' + fid + '" type="number" step="any" data-custom-field="' + esc(f.key) + '" placeholder="숫자" value="' + esc(v) + '">';
      } else if (f.type === 'date') {
        inputHtml = '<input id="' + fid + '" type="date" data-custom-field="' + esc(f.key) + '" value="' + esc(v) + '">';
      } else {
        inputHtml = '<input id="' + fid + '" type="text" maxlength="500" data-custom-field="' + esc(f.key) + '" placeholder="' + esc(f.label) + '" value="' + esc(v) + '">';
      }
      return '<div class="field"><label for="' + fid + '">' + esc(f.label) + '</label>' + inputHtml + '</div>';
    }
    var excluded = e ? new Set([e.id].concat(Array.from(EFM.descendantIds(e.id)))) : new Set();

    /* v1.2 — 구분 선택지는 현재 설정된 설비 분류 목록을 동적으로 반영 */
    var cats = EFM.getCategories();
    state.equipment.forEach(function (x) { if (x.category && cats.indexOf(x.category) === -1) cats.push(x.category); });
    var defaultCat = cats.indexOf('변압기') !== -1 ? '변압기' : (cats[0] || '기타');
    var curCat = get('category', defaultCat);
    if (curCat && cats.indexOf(curCat) === -1) cats.push(curCat);

    var curParent = get('parent_id', '');
    var parentOptions = '<option value="">— 최상위 (없음) —</option>';
    EFM.treeOrder(state.equipment).forEach(function (o) {
      var x = o.e;
      if (excluded.has(x.id)) return;
      parentOptions += '<option value="' + x.id + '"' + (String(curParent) === String(x.id) ? ' selected' : '') + '>' + '　'.repeat(o.depth) + esc(x.name) + (x.code ? ' (' + esc(x.code) + ')' : '') + '</option>';
    });
    var curStatus = get('status', '정상');
    var statusOptions = EFM.STATUSES.map(function (s) {
      return '<option value="' + s + '"' + (s === curStatus ? ' selected' : '') + '>' + s + '</option>';
    }).join('');

    var gridHtml =
      '<div class="eq-field-tools"><button type="button" class="btn btn-sm" id="eqFieldCfgBtn" title="표시할 항목 켜기/끄기 · 새 항목 추가">📋 항목 설정</button><span class="muted">표시할 항목을 켜고 끄거나 새 항목을 추가합니다</span></div>' +
      '<div class="form-grid">' +
        '<div class="field"><label for="eqName">설비명 <span class="req">*</span></label><input id="eqName" type="text" maxlength="120" placeholder="예) 변압기 TR-04" value="' + esc(get('name')) + '"></div>' +
        '<div class="field"><label for="eqCode">설비 코드</label><input id="eqCode" type="text" maxlength="60" placeholder="예) TR-04" value="' + esc(get('code')) + '"></div>' +
        '<div class="field"><label for="eqCat">구분 <span class="req">*</span></label>' +
          '<div class="cat-pick-row"><select id="eqCat">' + catOptionsHtml(cats, curCat) + '</select>' +
          '<button type="button" class="btn btn-sm" id="eqAddCatBtn" title="새 설비 분류를 여기서 바로 추가">＋ 분류</button></div>' +
          '<div class="cat-quick hidden" id="eqCatQuick">' +
            '<input id="eqNewCat" type="text" maxlength="40" placeholder="새 분류 이름 (예: 축전지반)">' +
            '<button type="button" class="btn btn-sm btn-primary" id="eqNewCatSave">추가</button>' +
            '<button type="button" class="btn btn-sm" id="eqNewCatCancel">취소</button>' +
          '</div>' +
          '<div class="field-error hidden" id="eqCatError"></div>' +
        '</div>' +
        '<div class="field"><label for="eqParent">상위 설비</label><select id="eqParent">' + parentOptions + '</select></div>';
    ['location', 'voltage', 'capacity', 'current_rating'].forEach(function (k) { gridHtml += builtinFieldHtml(k); });
    gridHtml += '<div class="field"><label for="eqStatus">상태</label><select id="eqStatus">' + statusOptions + '</select></div>';
    ['last_inspected', 'next_inspection'].forEach(function (k) { gridHtml += builtinFieldHtml(k); });
    EFM.visibleCustomFields().forEach(function (f) { gridHtml += customFieldHtml(f); });
    gridHtml += builtinFieldHtml('notes') + '</div>';

    EFM.openModal(id ? '설비 수정' : '설비 추가',
      '<form id="modalForm" novalidate autocomplete="off">' +
        '<div class="form-error hidden" id="formError"></div>' +
        gridHtml +
        '<div class="modal-actions"><button type="button" class="btn" data-close>취소</button><button type="submit" class="btn btn-primary" id="modalSubmit">' + (id ? '수정 저장' : '설비 추가') + '</button></div>' +
      '</form>', { wide: true });

    /* v1.2 — 설비 모달 안에서 새 분류 1초 만에 추가 */
    var addCatBtn = $('#eqAddCatBtn'), quick = $('#eqCatQuick'), newCatInput = $('#eqNewCat'), catErr = $('#eqCatError');
    function showCatErr(msg) {
      if (!msg) { catErr.classList.add('hidden'); catErr.textContent = ''; }
      else { catErr.textContent = msg; catErr.classList.remove('hidden'); }
    }
    function rebuildCatSelect(selected) {
      var sel = $('#eqCat');
      var list = EFM.getCategories();
      state.equipment.forEach(function (x) { if (x.category && list.indexOf(x.category) === -1) list.push(x.category); });
      if (selected && list.indexOf(selected) === -1) list.push(selected);
      sel.innerHTML = catOptionsHtml(list, selected);
      if (selected) sel.value = selected;
    }
    addCatBtn.addEventListener('click', function () {
      quick.classList.remove('hidden'); addCatBtn.classList.add('hidden'); showCatErr('');
      try { newCatInput.focus(); } catch (err) {}
    });
    $('#eqNewCatCancel').addEventListener('click', function () {
      quick.classList.add('hidden'); addCatBtn.classList.remove('hidden'); newCatInput.value = ''; showCatErr('');
    });
    function saveNewCategory() {
      var name = newCatInput.value.trim();
      if (!name) { showCatErr('새 분류 이름을 입력하세요.'); try { newCatInput.focus(); } catch (err) {} return; }
      if (name.length > 40) { showCatErr('분류 이름은 40자 이하로 입력하세요.'); return; }
      if (EFM.getCategories().indexOf(name) !== -1) { showCatErr("'" + name + "' 분류는 이미 있습니다."); return; }
      var b = $('#eqNewCatSave'); b.disabled = true;
      requestAddCategory(name).then(function (res) {
        applyCategoryInfo(res);
        rebuildCatSelect(name);
        newCatInput.value = ''; quick.classList.add('hidden'); addCatBtn.classList.remove('hidden'); showCatErr('');
        toast("'" + name + "' 분류가 추가되었습니다.");
        if (EFM.renderAll) EFM.renderAll();
      }).catch(function (err) { showCatErr(err.message); }).then(function () { b.disabled = false; });
    }
    $('#eqNewCatSave').addEventListener('click', saveNewCategory);
    newCatInput.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); saveNewCategory(); }
    });

    function collectFormValues() {
      var body = {
        name: $('#eqName') ? $('#eqName').value.trim() : '',
        code: $('#eqCode') ? $('#eqCode').value.trim() : '',
        category: $('#eqCat') ? $('#eqCat').value : '',
        parent_id: ($('#eqParent') && $('#eqParent').value) ? Number($('#eqParent').value) : null,
        status: $('#eqStatus') ? $('#eqStatus').value : '정상'
      };
      function take(fid, key) { var el = $('#' + fid); if (el) body[key] = el.value.trim(); }
      take('eqLoc', 'location'); take('eqVolt', 'voltage'); take('eqCap', 'capacity'); take('eqCur', 'current_rating');
      take('eqLast', 'last_inspected'); take('eqNext', 'next_inspection'); take('eqNotes', 'notes');
      var custom = {};
      EFM.visibleCustomFields().forEach(function (f) {
        var el = document.getElementById('eqCf_' + f.key);
        if (el) custom[f.key] = el.value.trim();
      });
      body.custom_fields = custom;
      return body;
    }

    /* v1.3 — 설비 모달 안의 [📋 항목 설정] 바로 가기 (항목 설정 후 입력값 유지한 채 돌아옴) */
    var fieldCfgBtn = $('#eqFieldCfgBtn');
    if (fieldCfgBtn) fieldCfgBtn.addEventListener('click', function () {
      var draft = collectFormValues();
      EFM.openFieldModal({ onClose: function () { openEquipModal(id, draft); } });
    });

    $('#modalForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var name = $('#eqName').value.trim();
      if (!name) { EFM.setFormError('설비명을 입력하세요.'); $('#eqName').focus(); return; }
      var body = collectFormValues();
      var btn = $('#modalSubmit'); btn.disabled = true;
      var req = id ? api('/api/equipment/' + id, { method: 'PUT', body: body }) : api('/api/equipment', { method: 'POST', body: body });
      req.then(function (saved) {
        EFM.closeModal();
        toast(id ? '설비 정보가 수정되었습니다.' : "'" + saved.name + "' 설비가 추가되었습니다.");
        state.selectedId = saved.id; state.detailOpen = true;
        if (saved.parent_id != null) state.expanded.add(saved.parent_id);
        state.expanded.add(saved.id);
        return EFM.refreshAll();
      }).catch(function (err) { EFM.setFormError(err.message); btn.disabled = false; });
    });
  }

  function confirmDeleteEquip(id) {
    var e = state.equipment.find(function (x) { return x.id === id; }); if (!e) return;
    var kids = state.equipment.filter(function (x) { return x.parent_id === id; });
    var parts = state.parts.filter(function (p) { return p.equipment_id === id; });
    var logs = state.logs.filter(function (l) { return l.equipment_id === id; });
    var msg = '<b>' + esc(e.name) + '</b>' + (e.code ? ' (' + esc(e.code) + ')' : '') + ' 설비를 삭제할까요?';
    if (kids.length) msg += '<br>하위 설비 ' + kids.length + '개는 상위 설비로 이동합니다.';
    if (parts.length || logs.length) msg += '<br>연결된 부품 ' + parts.length + '개와 이력 ' + logs.length + '건은 지워지지 않고 "공통/미지정"으로 남습니다.';
    msg += '<br><span class="muted">이 작업은 되돌릴 수 없습니다.</span>';
    EFM.openConfirm({
      title: '설비 삭제', message: msg, confirmLabel: '삭제', danger: true,
      onConfirm: function () {
        return api('/api/equipment/' + id, { method: 'DELETE' }).then(function () {
          state.selectedId = null; state.detailOpen = false;
          toast('설비가 삭제되었습니다.');
          return EFM.refreshAll();
        });
      }
    });
  }

  /* ---------------- 설비 항목 설정 (v1.3) ---------------- */
  var fieldModalState = { editingKey: null, deletingKey: null };

  function fieldsPayload(info) {
    var builtin = {};
    (info.builtin_fields || []).forEach(function (f) {
      builtin[f.key] = { visible: f.visible !== false, label: f.label };
    });
    var custom = (info.custom_fields || []).map(function (f) {
      return { key: f.key, label: f.label, type: f.type, options: (f.options || []).slice(), visible: f.visible !== false };
    });
    return { builtin: builtin, custom: custom };
  }

  function renderFieldModal(opts) {
    var info = EFM.getFieldsInfo();
    var builtinRows = (info.builtin_fields || []).map(function (f) {
      var visible = f.visible !== false;
      var editing = fieldModalState.editingKey === f.key;
      var nameHtml = editing
        ? '<span class="fld-edit"><input id="fieldRenameInput" class="fld-rename-input" type="text" maxlength="40" value="' + esc(f.label) + '"><button type="button" class="btn btn-sm btn-primary" data-field-rename-save="' + esc(f.key) + '">저장</button><button type="button" class="btn btn-sm" data-field-rename-cancel>취소</button></span>'
        : '<span class="fld-name">' + esc(f.label) + '</span>';
      return '<div class="fld-item">' +
        '<span class="fld-ico">🏷️</span>' + nameHtml +
        '<span class="fld-tag">기본</span>' +
        '<span class="fld-actions">' +
          (editing ? '' : '<button type="button" class="btn btn-sm" data-field-rename="' + esc(f.key) + '">✏️ 이름 수정</button>') +
          '<button type="button" class="fld-toggle ' + (visible ? 'on' : 'off') + '" data-field-toggle="' + esc(f.key) + '" title="클릭하여 ' + (visible ? '숨김' : '표시') + '으로 전환" aria-pressed="' + (visible ? 'true' : 'false') + '"><span class="fld-knob"></span><span class="fld-toggle-text">' + (visible ? '표시' : '숨김') + '</span></button>' +
        '</span></div>';
    }).join('');

    var customFields = info.custom_fields || [];
    var customRows = customFields.map(function (f) {
      var visible = f.visible !== false;
      var editing = fieldModalState.editingKey === f.key;
      var deleting = fieldModalState.deletingKey === f.key;
      var nameHtml = editing
        ? '<span class="fld-edit"><input id="fieldRenameInput" class="fld-rename-input" type="text" maxlength="40" value="' + esc(f.label) + '"><button type="button" class="btn btn-sm btn-primary" data-field-rename-save="' + esc(f.key) + '">저장</button><button type="button" class="btn btn-sm" data-field-rename-cancel>취소</button></span>'
        : '<span class="fld-name">' + esc(f.label) + '</span>';
      var actions;
      if (editing) {
        actions = '';
      } else if (deleting) {
        actions = '<span class="fld-confirm">삭제할까요? 설비에 입력된 값도 함께 지워집니다. <button type="button" class="btn btn-sm btn-danger-solid" data-field-delete-yes="' + esc(f.key) + '">삭제</button><button type="button" class="btn btn-sm" data-field-delete-no>취소</button></span>';
      } else {
        actions = '<button type="button" class="btn btn-sm" data-field-rename="' + esc(f.key) + '">✏️ 이름 수정</button>' +
          '<button type="button" class="btn btn-sm btn-danger" data-field-delete="' + esc(f.key) + '">🗑 삭제</button>' +
          '<button type="button" class="fld-toggle ' + (visible ? 'on' : 'off') + '" data-field-toggle="' + esc(f.key) + '" title="클릭하여 ' + (visible ? '숨김' : '표시') + '으로 전환" aria-pressed="' + (visible ? 'true' : 'false') + '"><span class="fld-knob"></span><span class="fld-toggle-text">' + (visible ? '표시' : '숨김') + '</span></button>';
      }
      return '<div class="fld-item custom">' +
        '<span class="fld-ico">🧩</span>' + nameHtml +
        '<span class="fld-tag custom">사용자</span>' +
        '<span class="fld-type">' + esc(EFM.FIELD_TYPE_LABELS[f.type] || f.type) + '</span>' +
        (f.type === 'select' && f.options && f.options.length ? '<span class="fld-opts muted">' + esc(f.options.join(', ')) + '</span>' : '') +
        '<span class="fld-actions">' + actions + '</span></div>';
    }).join('');

    var body =
      '<p class="modal-desc">설비에 표시할 <b>항목</b>을 켜고 끄거나, 회사에 맞는 <b>새 항목</b>(예: 제조사·설치연도·절연저항)을 추가합니다. 바꾼 내용은 <b>설비 추가·수정 모달, 설비 트리, 상세 패널, CSV 내보내기·양식, AI 변환 프롬프트</b>에 바로 반영됩니다.</p>' +
      '<div class="form-error hidden" id="formError"></div>' +
      '<div class="fld-section-title">기본 항목 <span class="muted">스위치를 한 번 누르면 표시 ↔ 숨김</span></div>' +
      '<div class="fld-list" id="fieldBuiltinList">' + builtinRows + '</div>' +
      '<div class="fld-section-title">사용자 항목 <span class="muted">이름 수정 · 삭제 가능</span></div>' +
      (customRows ? '<div class="fld-list" id="fieldCustomList">' + customRows + '</div>' : '<div class="fld-empty" id="fieldCustomList">아직 추가한 사용자 항목이 없습니다. 아래에서 새 항목을 추가해 보세요.</div>') +
      '<form id="fieldAddForm" novalidate autocomplete="off">' +
        '<div class="fld-section-title">➕ 새 항목 추가</div>' +
        '<div class="fld-add-grid">' +
          '<div class="field"><label for="fieldNewLabel">항목 이름</label><input id="fieldNewLabel" type="text" maxlength="40" placeholder="예) 제조사, 설치연도, 절연저항"></div>' +
          '<div class="field"><label for="fieldNewType">입력 형식</label><select id="fieldNewType"><option value="text">텍스트</option><option value="number">숫자</option><option value="date">날짜</option><option value="select">선택목록</option></select></div>' +
          '<div class="field hidden" id="fieldNewOptionsWrap"><label for="fieldNewOptions">선택목록 값 (쉼표로 구분)</label><input id="fieldNewOptions" type="text" placeholder="예) 22.9kV, 380/220V, 110V"></div>' +
          '<div class="field fld-add-btn"><button type="submit" class="btn btn-primary" id="fieldAddSubmit">➕ 항목 추가</button></div>' +
        '</div>' +
        '<div class="hint">현재 사용자 항목 <b id="fieldCustomCount">' + customFields.length + '</b>개 · 최대 30개 · 이름 40자 이하 · 기본 항목 이름은 사용할 수 없습니다.</div>' +
      '</form>' +
      '<div class="modal-actions"><button type="button" class="btn" id="fieldCloseBtn">닫기</button><button type="button" class="btn btn-primary" id="fieldDoneBtn">완료</button></div>';

    EFM.openModal('📋 설비 항목 설정', body, { wide: true });

    function closeFieldModal() {
      EFM.closeModal();
      if (opts && typeof opts.onClose === 'function') opts.onClose();
    }
    function rerender(res, msg) {
      fieldModalState.editingKey = null;
      fieldModalState.deletingKey = null;
      if (res) EFM.applyFieldsInfo(res);
      renderFieldModal(opts);
      if (msg) toast(msg);
      if (EFM.renderAll) EFM.renderAll();
    }
    function send(mutate, msg) {
      if (!EFM.ensureEditable()) return;
      var next = fieldsPayload(EFM.getFieldsInfo());
      mutate(next);
      api('/api/fields', { method: 'PUT', body: next }).then(function (res) {
        rerender(res, msg);
      }).catch(function (err) { toast(err.message, 'err'); });
    }

    var closeBtn = $('#fieldCloseBtn'), doneBtn = $('#fieldDoneBtn');
    if (closeBtn) closeBtn.addEventListener('click', closeFieldModal);
    if (doneBtn) doneBtn.addEventListener('click', closeFieldModal);

    $$('#modalBody [data-field-toggle]').forEach(function (b) {
      b.addEventListener('click', function () {
        var key = b.getAttribute('data-field-toggle');
        send(function (next) {
          if (key.indexOf('cf_') === 0) {
            next.custom.forEach(function (c) { if (c.key === key) c.visible = !c.visible; });
          } else {
            next.builtin[key].visible = !next.builtin[key].visible;
          }
        }, '항목 표시 설정이 저장되었습니다.');
      });
    });

    $$('#modalBody [data-field-rename]').forEach(function (b) {
      b.addEventListener('click', function () {
        fieldModalState.editingKey = b.getAttribute('data-field-rename');
        fieldModalState.deletingKey = null;
        renderFieldModal(opts);
        try { var inp = $('#fieldRenameInput'); if (inp) { inp.focus(); inp.select(); } } catch (e) {}
      });
    });
    $$('#modalBody [data-field-rename-cancel]').forEach(function (b) {
      b.addEventListener('click', function () { fieldModalState.editingKey = null; renderFieldModal(opts); });
    });
    $$('#modalBody [data-field-rename-save]').forEach(function (b) {
      b.addEventListener('click', function () {
        var key = b.getAttribute('data-field-rename-save');
        var inp = $('#fieldRenameInput');
        var newLabel = inp ? inp.value.trim() : '';
        if (!newLabel) { EFM.setFormError('항목 이름을 입력하세요.'); return; }
        if (newLabel.length > 40) { EFM.setFormError('항목 이름은 40자 이하로 입력하세요.'); return; }
        send(function (next) {
          if (key.indexOf('cf_') === 0) next.custom.forEach(function (c) { if (c.key === key) c.label = newLabel; });
          else next.builtin[key].label = newLabel;
        }, "항목 이름이 '" + newLabel + "'(으)로 바뀌었습니다.");
      });
    });
    var renameInput = $('#fieldRenameInput');
    if (renameInput) renameInput.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') {
        ev.preventDefault(); ev.stopPropagation();
        var sb = $('#modalBody [data-field-rename-save]'); if (sb) sb.click();
      } else if (ev.key === 'Escape') {
        ev.stopPropagation(); fieldModalState.editingKey = null; renderFieldModal(opts);
      }
    });

    $$('#modalBody [data-field-delete]').forEach(function (b) {
      b.addEventListener('click', function () {
        fieldModalState.deletingKey = b.getAttribute('data-field-delete');
        fieldModalState.editingKey = null;
        renderFieldModal(opts);
      });
    });
    $$('#modalBody [data-field-delete-no]').forEach(function (b) {
      b.addEventListener('click', function () { fieldModalState.deletingKey = null; renderFieldModal(opts); });
    });
    $$('#modalBody [data-field-delete-yes]').forEach(function (b) {
      b.addEventListener('click', function () {
        var key = b.getAttribute('data-field-delete-yes');
        send(function (next) { next.custom = next.custom.filter(function (c) { return c.key !== key; }); }, '사용자 항목이 삭제되었습니다.');
      });
    });

    var typeSel = $('#fieldNewType');
    if (typeSel) typeSel.addEventListener('change', function () {
      var wrap = $('#fieldNewOptionsWrap');
      if (wrap) wrap.classList.toggle('hidden', typeSel.value !== 'select');
    });
    var addForm = $('#fieldAddForm');
    if (addForm) addForm.addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var label = $('#fieldNewLabel').value.trim();
      var type = $('#fieldNewType').value;
      if (!label) { EFM.setFormError('항목 이름을 입력하세요.'); $('#fieldNewLabel').focus(); return; }
      if (label.length > 40) { EFM.setFormError('항목 이름은 40자 이하로 입력하세요.'); return; }
      var options = [];
      if (type === 'select') {
        options = $('#fieldNewOptions').value.split(',').map(function (s) { return s.trim(); }).filter(function (s, i, arr) { return s && arr.indexOf(s) === i; });
        if (!options.length) { EFM.setFormError('선택목록은 쉼표로 구분해 1개 이상 입력하세요. 예) 22.9kV, 380/220V'); $('#fieldNewOptions').focus(); return; }
      }
      if (!EFM.ensureEditable()) return;
      var addBtn = $('#fieldAddSubmit'); if (addBtn) addBtn.disabled = true;
      var next = fieldsPayload(EFM.getFieldsInfo());
      next.custom.push({ label: label, type: type, options: options, visible: true });
      api('/api/fields', { method: 'PUT', body: next }).then(function (res) {
        fieldModalState.editingKey = null; fieldModalState.deletingKey = null;
        EFM.applyFieldsInfo(res);
        renderFieldModal(opts);
        toast("'" + label + "' 항목이 추가되었습니다.");
        if (EFM.renderAll) EFM.renderAll();
        try { var el = $('#fieldNewLabel'); if (el) el.focus(); } catch (e) {}
      }).catch(function (err) {
        if (addBtn) addBtn.disabled = false;
        EFM.setFormError(err.message);
      });
    });
  }

  function openFieldModal(opts) {
    opts = opts || {};
    fieldModalState = { editingKey: null, deletingKey: null };
    EFM.refreshFields().then(function (info) {
      EFM.applyFieldsInfo(info);
      renderFieldModal(opts);
    }).catch(function (err) { toast(err.message, 'err'); });
  }

  EFM.renderFilterOptions = renderFilterOptions;
  EFM.renderTree = renderTree;
  EFM.selectEquip = selectEquip;
  EFM.expandAll = expandAll;
  EFM.collapseAll = collapseAll;
  EFM.renderDetail = renderDetail;
  EFM.openEquipModal = openEquipModal;
  EFM.confirmDeleteEquip = confirmDeleteEquip;
  EFM.openCategoryModal = openCategoryModal;
  EFM.applyCategoryInfo = applyCategoryInfo;
  EFM.requestAddCategory = requestAddCategory;
  EFM.requestRemoveCategory = requestRemoveCategory;
  EFM.openFieldModal = openFieldModal;
})(window.EFM);
