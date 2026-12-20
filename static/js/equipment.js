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
  function equipRowHtml(e, depth, hasKids, expanded, dim) {
    var ni = EFM.inspectionInfo(e.next_inspection);
    return '<tr class="equip-row' + (state.selectedId === e.id ? ' selected' : '') + (dim ? ' dim' : '') + '" data-id="' + e.id + '">' +
      '<td><div class="tree-cell" style="padding-left:' + (depth * 22) + 'px">' +
        (hasKids ? '<button type="button" class="tree-toggle" data-toggle="' + e.id + '" title="' + (expanded ? '접기' : '펼치기') + '">' + (expanded ? '▾' : '▸') + '</button>' : '<span class="tree-leaf"></span>') +
        '<span class="equip-name">' + esc(e.name) + '</span></div></td>' +
      '<td class="mono">' + (esc(e.code) || '-') + '</td>' +
      '<td>' + esc(e.category) + '</td>' +
      '<td>' + EFM.statusBadge(e.status) + '</td>' +
      '<td class="mono">' + (esc(e.voltage) || '-') + '</td>' +
      '<td class="mono">' + (esc(e.current_rating) || '-') + '</td>' +
      '<td class="mono">' + (esc(e.capacity) || '-') + '</td>' +
      '<td class="mono">' + (esc(e.last_inspected) || '-') + '</td>' +
      '<td class="mono ' + ni.cls + '">' + ni.text + '</td>' +
    '</tr>';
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
        rows.push(equipRowHtml(e, depth, hasKids, expanded, filtering && !matched.has(e.id)));
        if (expanded) walk(e.id, depth + 1);
      });
    }
    walk(null, 0);

    if (!rows.length) {
      if (!all.length) {
        tbody.innerHTML = EFM.emptyRow(9, '<div class="empty-msg"><div class="empty-ico">⚡</div>등록된 설비가 없습니다.<br><span class="muted">새 설비를 추가하거나, 샘플 데이터로 먼저 사용해 보세요.</span><div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-add-equip>➕ 설비 추가</button><button type="button" class="btn btn-sm" data-load-sample>샘플 데이터 넣기</button></div></div>');
      } else {
        tbody.innerHTML = EFM.emptyRow(9, '<div class="empty-msg">조건에 맞는 설비가 없습니다.<div class="empty-actions"><button type="button" class="btn btn-sm" data-reset-filters>필터 초기화</button></div></div>');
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
    var ni = EFM.inspectionInfo(e.next_inspection);
    var alertHtml = '';
    var d = EFM.daysFromToday(e.next_inspection);
    if (e.status === '고장') alertHtml = '<div class="detail-alert bad">🚨 고장 상태 — 수리를 기록하고 상태를 갱신하세요.</div>';
    else if (e.status === '점검필요') alertHtml = '<div class="detail-alert' + (d != null && d <= 0 ? ' bad' : '') + '">⚠️ 점검 필요' + (d != null && d < 0 ? ' · 점검 기한 ' + (-d) + '일 경과' : (d === 0 ? ' · 오늘이 점검 기한' : '')) + '</div>';
    else if (d != null && d < 0) alertHtml = '<div class="detail-alert">⚠️ 점검 기한이 ' + (-d) + '일 지났습니다.</div>';
    else if (d != null && d <= 14) alertHtml = '<div class="detail-alert">⏰ 차기 점검일이 ' + (d === 0 ? '오늘' : d + '일 남았습니다') + '.</div>';

    var parentHtml = (e.parent_id != null && e.parent_name)
      ? '<button type="button" class="link-btn" data-action="goto-equip" data-id="' + e.parent_id + '">' + esc(e.parent_name) + '</button>'
      : '<span class="muted">최상위</span>';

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
      '<div class="detail-section"><h3>기본 정보</h3><dl class="info-grid">' +
        '<div><dt>상위 설비</dt><dd>' + parentHtml + '</dd></div>' +
        '<div><dt>하위 설비</dt><dd>' + kids.length + '개</dd></div>' +
        '<div><dt>설치 위치</dt><dd>' + (esc(e.location) || '-') + '</dd></div>' +
        '<div><dt>전압</dt><dd>' + (esc(e.voltage) || '-') + '</dd></div>' +
        '<div><dt>용량</dt><dd>' + (esc(e.capacity) || '-') + '</dd></div>' +
        '<div><dt>정격전류</dt><dd>' + (esc(e.current_rating) || '-') + '</dd></div>' +
        '<div><dt>최근 점검일</dt><dd class="mono">' + (esc(e.last_inspected) || '-') + '</dd></div>' +
        '<div><dt>차기 점검일</dt><dd class="mono ' + ni.cls + '">' + ni.text + '</dd></div>' +
      '</dl>' + (e.notes ? '<div class="notes-box"><span>비고</span><p>' + esc(e.notes) + '</p></div>' : '') + '</div>' +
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
      if (e) return e[k] == null ? '' : e[k];
      return p[k] != null ? p[k] : (def != null ? def : '');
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

    EFM.openModal(id ? '설비 수정' : '설비 추가',
      '<form id="modalForm" novalidate autocomplete="off">' +
        '<div class="form-error hidden" id="formError"></div>' +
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
          '<div class="field"><label for="eqParent">상위 설비</label><select id="eqParent">' + parentOptions + '</select></div>' +
          '<div class="field full"><label for="eqLoc">설치 위치</label><input id="eqLoc" type="text" maxlength="200" placeholder="예) 본관 지하 1층 전기실" value="' + esc(get('location')) + '"></div>' +
          '<div class="field"><label for="eqVolt">전압</label><input id="eqVolt" type="text" maxlength="60" placeholder="예) 380/220 V" value="' + esc(get('voltage')) + '"></div>' +
          '<div class="field"><label for="eqCap">용량</label><input id="eqCap" type="text" maxlength="60" placeholder="예) 1,000 kVA" value="' + esc(get('capacity')) + '"></div>' +
          '<div class="field"><label for="eqCur">정격전류</label><input id="eqCur" type="text" maxlength="60" placeholder="예) 1,200 A" value="' + esc(get('current_rating')) + '"></div>' +
          '<div class="field"><label for="eqStatus">상태</label><select id="eqStatus">' + statusOptions + '</select></div>' +
          '<div class="field"><label for="eqLast">최근 점검일</label><input id="eqLast" type="date" value="' + esc(get('last_inspected')) + '"></div>' +
          '<div class="field"><label for="eqNext">차기 점검일</label><input id="eqNext" type="date" value="' + esc(get('next_inspection')) + '"></div>' +
          '<div class="field full"><label for="eqNotes">비고</label><textarea id="eqNotes" rows="3" maxlength="2000" placeholder="설비 상태, 특이사항, 이력 메모">' + esc(get('notes')) + '</textarea></div>' +
        '</div>' +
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

    $('#modalForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      EFM.setFormError('');
      var name = $('#eqName').value.trim();
      if (!name) { EFM.setFormError('설비명을 입력하세요.'); $('#eqName').focus(); return; }
      var body = {
        name: name, code: $('#eqCode').value.trim(), category: $('#eqCat').value,
        parent_id: $('#eqParent').value ? Number($('#eqParent').value) : null,
        location: $('#eqLoc').value.trim(), voltage: $('#eqVolt').value.trim(),
        capacity: $('#eqCap').value.trim(), current_rating: $('#eqCur').value.trim(),
        status: $('#eqStatus').value, last_inspected: $('#eqLast').value, next_inspection: $('#eqNext').value,
        notes: $('#eqNotes').value.trim()
      };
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
})(window.EFM);
