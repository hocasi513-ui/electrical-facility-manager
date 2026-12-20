/* =====================================================================
   전기 설비 관리 시스템 v1.2 — state.js
   공통 상수 · 전역 상태(state) · DOM/문자열 유틸 · 배지/토스트 · 모달 공통 틀
   (모든 모듈은 window.EFM 네임스페이스를 공유한다. 이 파일이 가장 먼저 로드된다.)
   ===================================================================== */
window.EFM = window.EFM || {};
(function (EFM) {
  'use strict';

  EFM.APP_VERSION = '1.3.0';
  EFM.LS_WORKER = 'efm_worker';
  EFM.LS_EDIT_TOKEN = 'efm_edit_token';

  /* 샘플 데이터 기본 구성 (안내 문구용) */
  EFM.SAMPLE_INFO = { eq: 12, parts: 14, logs: 10 };

  EFM.STATUS_CLASS = { '정상': 'ok', '점검필요': 'warn', '고장': 'bad', '대기': 'idle' };
  EFM.WORK_CLASS = { '정기점검': 'blue', '부품교체': 'violet', '고장수리': 'red', '예방정비': 'green', '측정시험': 'cyan' };
  EFM.STATUSES = ['정상', '점검필요', '고장', '대기'];
  EFM.WORK_TYPES = ['정기점검', '부품교체', '고장수리', '예방정비', '측정시험'];

  /* v1.2 설비 분류 기본 목록 (실제 목록은 서버 /api/categories 의 state.categories) */
  EFM.DEFAULT_CATEGORIES = ['변전실', '변압기', '메인판넬', '서브판넬', '발전기', 'UPS', '외등설비', '피뢰설비', '기타'];
  EFM.CAT_ICON = {
    '변전실': '🏭', '변압기': '🔋', '메인판넬': '🗄️', '서브판넬': '📟',
    '발전기': '⚡', 'UPS': '🔌', '외등설비': '💡', '피뢰설비': '🌩️', '기타': '⚙️'
  };

  /* v1.3 설비 항목(필드) 기본값 — 실제 설정은 서버 /api/fields 의 state.fields */
  EFM.CORE_FIELD_DEFS = [
    { key: 'name', label: '설비명' }, { key: 'code', label: '설비코드' }, { key: 'category', label: '구분' },
    { key: 'parent_id', label: '상위설비' }, { key: 'status', label: '상태' }
  ];
  EFM.DEFAULT_BUILTIN_FIELD_DEFS = [
    { key: 'location', label: '설치위치', visible: true },
    { key: 'voltage', label: '전압', visible: true },
    { key: 'capacity', label: '용량', visible: true },
    { key: 'current_rating', label: '정격전류', visible: true },
    { key: 'last_inspected', label: '최근 점검일', visible: true },
    { key: 'next_inspection', label: '차기 점검일', visible: true },
    { key: 'notes', label: '비고', visible: true }
  ];
  EFM.FIELD_TYPE_LABELS = { text: '텍스트', number: '숫자', date: '날짜', select: '선택목록' };
  /* 트리 표에 열로 보여 줄 기본 항목 순서 (비고는 상세 패널에만 표시) */
  EFM.TREE_BUILTIN_ORDER = ['location', 'voltage', 'capacity', 'current_rating', 'last_inspected', 'next_inspection'];

  /* 전역 상태 */
  var state = {
    view: 'equipment',
    equipment: [], parts: [], logs: [],
    categories: [], categoryInfo: null,
    fields: null,
    dashboard: null, serverInfo: null, settings: null,
    selectedId: null, detailOpen: false,
    expanded: new Set(), expandedInit: false,
    search: '',
    f: { cat: '', status: '', partEquip: '', partLow: false, logEquip: '', logType: '' },
    modalOpen: false,
    worker: '',
    editToken: '', editUnlocked: false, editLockEnabled: false
  };
  EFM.state = state;

  /* ---------------- DOM / 문자열 유틸 ---------------- */
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function esc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function norm(s) { return String(s == null ? '' : s).toLowerCase(); }
  function fmtNum(n) { try { return Number(n || 0).toLocaleString('ko-KR'); } catch (e) { return String(n || 0); } }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function todayLocal() { var d = new Date(); return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()); }
  function serverToday() { return (state.dashboard && state.dashboard.today) || todayLocal(); }

  function daysFromToday(dateStr) {
    if (!dateStr) return null;
    var p = dateStr.split('-').map(Number);
    if (p.length !== 3 || p.some(isNaN)) return null;
    var now = new Date();
    var t0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    var t1 = new Date(p[0], p[1] - 1, p[2]);
    return Math.round((t1 - t0) / 86400000);
  }
  function shortTime(t) { if (!t) return ''; var p = String(t).split(' '); return p.length === 2 ? p[1].slice(0, 5) : String(t); }

  function debounce(fn, ms) {
    var t = null;
    return function () {
      var args = arguments;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(null, args); }, ms);
    };
  }
  function isMobile() { return window.matchMedia('(max-width: 1100px)').matches; }

  /* ---------------- 배지 / 날짜 표시 ---------------- */
  function statusBadge(s) {
    var c = EFM.STATUS_CLASS[s] || 'idle';
    return '<span class="status st-' + c + '">' + esc(s || '-') + '</span>';
  }
  function workBadge(t) {
    var c = EFM.WORK_CLASS[t] || 'blue';
    return '<span class="wt wt-' + c + '">' + esc(t || '-') + '</span>';
  }
  function inspectionInfo(dateStr) {
    if (!dateStr) return { cls: '', text: '-' };
    var d = daysFromToday(dateStr);
    if (d == null) return { cls: '', text: esc(dateStr) };
    if (d < 0) return { cls: 'date-over', text: esc(dateStr) + ' (D+' + (-d) + ')' };
    if (d === 0) return { cls: 'date-over', text: esc(dateStr) + ' (오늘)' };
    if (d <= 14) return { cls: 'date-soon', text: esc(dateStr) + ' (D-' + d + ')' };
    return { cls: '', text: esc(dateStr) };
  }

  /* ---------------- 설비 항목(필드) 도우미 (v1.3) ---------------- */
  function defaultFieldsInfo() {
    return {
      ok: true,
      core_fields: EFM.CORE_FIELD_DEFS.map(function (c) { return { key: c.key, label: c.label, required: true, custom: false }; }),
      builtin_fields: EFM.DEFAULT_BUILTIN_FIELD_DEFS.map(function (f) {
        return { key: f.key, label: f.label, default_label: f.label, visible: f.visible !== false, custom: false };
      }),
      custom_fields: []
    };
  }
  function getFieldsInfo() {
    if (state.fields && state.fields.builtin_fields) return state.fields;
    return defaultFieldsInfo();
  }
  function builtinFields() { return (getFieldsInfo().builtin_fields || []).slice(); }
  function customFields() { return (getFieldsInfo().custom_fields || []).slice(); }
  function visibleBuiltinFields() { return builtinFields().filter(function (f) { return f.visible !== false; }); }
  function visibleCustomFields() { return customFields().filter(function (f) { return f.visible !== false; }); }
  function builtinField(key) {
    var list = builtinFields();
    for (var i = 0; i < list.length; i++) if (list[i].key === key) return list[i];
    return null;
  }
  function builtinVisible(key) {
    var f = builtinField(key);
    return !f || f.visible !== false;
  }
  function builtinLabel(key, fallback) {
    var f = builtinField(key);
    return (f && f.label) || fallback || key;
  }
  function applyFieldsInfo(info) {
    if (info && info.builtin_fields) state.fields = info;
    return state.fields;
  }

  /* ---------------- 설비 분류 도우미 (v1.2) ---------------- */
  function getCategories() {
    if (state.categories && state.categories.length) return state.categories.slice();
    return EFM.DEFAULT_CATEGORIES.slice();
  }
  function catIcon(name) {
    if (EFM.CAT_ICON[name]) return EFM.CAT_ICON[name];
    var s = String(name || '');
    if (/발전/.test(s)) return '⚡';
    if (/ups|무정전/i.test(s)) return '🔌';
    if (/외등|조명|가로등/.test(s)) return '💡';
    if (/피뢰|접지/.test(s)) return '🌩️';
    if (/축전지|배터리|충전|정류/.test(s)) return '🔋';
    if (/태양광|solar/i.test(s)) return '☀️';
    return '🏷️';
  }

  /* ---------------- 토스트 ---------------- */
  function toast(msg, type) {
    var box = $('#toastBox');
    var el = document.createElement('div');
    el.className = 'toast ' + (type || 'ok');
    el.textContent = msg;
    box.appendChild(el);
    requestAnimationFrame(function () { el.classList.add('show'); });
    setTimeout(function () {
      el.classList.remove('show');
      setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 300);
    }, 3800);
  }

  /* ---------------- 모달 공통 ---------------- */
  function openModal(title, bodyHtml, opts) {
    opts = opts || {};
    $('#modalTitle').textContent = title;
    $('#modalBody').innerHTML = bodyHtml;
    var modal = $('#modalOverlay .modal');
    modal.classList.toggle('modal-wide', !!opts.wide);
    modal.classList.toggle('modal-sm', !!opts.small);
    modal.classList.toggle('modal-xl', !!opts.xl);
    $('#modalOverlay').classList.remove('hidden');
    state.modalOpen = true;
    document.body.style.overflow = 'hidden';
    var f = $('#modalBody').querySelector('input:not([type=hidden]):not([disabled]), select, textarea');
    if (f) setTimeout(function () { try { f.focus(); } catch (e) {} }, 40);
  }
  function closeModal() {
    $('#modalOverlay').classList.add('hidden');
    $('#modalBody').innerHTML = '';
    state.modalOpen = false;
    document.body.style.overflow = '';
  }
  function setFormError(msg) {
    var el = $('#formError');
    if (!el) return;
    if (!msg) { el.classList.add('hidden'); el.textContent = ''; }
    else { el.textContent = msg; el.classList.remove('hidden'); }
  }
  function openConfirm(opts) {
    openModal(opts.title, '<div class="confirm-box"><div class="confirm-msg">' + opts.message + '</div>' +
      '<div class="form-error hidden" id="formError"></div>' +
      '<div class="confirm-actions"><button type="button" class="btn" data-close>취소</button>' +
      '<button type="button" class="btn ' + (opts.danger ? 'btn-danger-solid' : 'btn-primary') + '" id="confirmOkBtn">' + esc(opts.confirmLabel || '확인') + '</button></div></div>', { small: true });
    var okBtn = $('#confirmOkBtn');
    okBtn.addEventListener('click', function () {
      okBtn.disabled = true; okBtn.textContent = '처리 중…';
      Promise.resolve().then(opts.onConfirm).then(function () {
        closeModal();
      }).catch(function (err) {
        okBtn.disabled = false; okBtn.textContent = opts.confirmLabel || '확인';
        setFormError(err.message);
      });
    });
  }

  /* ---------------- 클립보드 복사 ---------------- */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return fallbackCopy(text); });
    }
    return Promise.resolve(fallbackCopy(text));
  }
  function fallbackCopy(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.focus(); ta.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (e) { return false; }
  }

  /* ---------------- 목록 / 트리 도우미 ---------------- */
  function fillSelect(sel, opts, cur) {
    if (!sel) return '';
    var curS = cur == null ? '' : String(cur);
    sel.innerHTML = opts.map(function (o) {
      return '<option value="' + esc(String(o.value)) + '"' + (String(o.value) === curS ? ' selected' : '') + '>' + esc(o.label) + '</option>';
    }).join('');
    return sel.value;
  }

  function treeOrder(list) {
    var byId = new Map(list.map(function (e) { return [e.id, e]; }));
    var children = new Map(), roots = [];
    list.forEach(function (e) {
      if (e.parent_id != null && byId.has(e.parent_id)) {
        if (!children.has(e.parent_id)) children.set(e.parent_id, []);
        children.get(e.parent_id).push(e);
      } else roots.push(e);
    });
    var out = [], seen = new Set();
    function walk(e, depth) {
      if (seen.has(e.id)) return;
      seen.add(e.id);
      out.push({ e: e, depth: depth });
      (children.get(e.id) || []).forEach(function (c) { walk(c, depth + 1); });
    }
    roots.forEach(function (r) { walk(r, 0); });
    list.forEach(function (e) { if (!seen.has(e.id)) walk(e, 0); });
    return out;
  }

  /* id 하위(자손) 설비 id 집합 — children 맵으로 한 번만 훑는다 (1,100대 이상도 빠르게) */
  function descendantIds(id) {
    var children = new Map();
    state.equipment.forEach(function (e) {
      if (e.parent_id != null) {
        if (!children.has(e.parent_id)) children.set(e.parent_id, []);
        children.get(e.parent_id).push(e.id);
      }
    });
    var out = new Set(), stack = (children.get(id) || []).slice();
    while (stack.length) {
      var cur = stack.pop();
      if (out.has(cur)) continue;
      out.add(cur);
      (children.get(cur) || []).forEach(function (cid) { stack.push(cid); });
    }
    return out;
  }

  function emptyRow(colspan, html) {
    return '<tr class="empty-row"><td colspan="' + colspan + '">' + html + '</td></tr>';
  }

  /* ---------------- 검색 일치 판정 ---------------- */
  function equipMatches(e, q) {
    var vals = [e.name, e.code, e.category, e.location, e.voltage, e.capacity, e.current_rating, e.status, e.notes, e.last_inspected, e.next_inspection];
    var cf = e.custom_fields || {};
    Object.keys(cf).forEach(function (k) { vals.push(cf[k]); });
    return vals.some(function (v) { return norm(v).indexOf(q) !== -1; });
  }
  function partMatches(p, q) {
    return [p.name, p.category, p.spec, p.location, p.notes, p.equipment_name, String(p.stock_qty), String(p.min_stock)]
      .some(function (v) { return norm(v).indexOf(q) !== -1; });
  }
  function logMatches(l, q) {
    return [l.work_date, l.work_type, l.worker, l.description, l.notes, l.equipment_name, l.part_name]
      .some(function (v) { return norm(v).indexOf(q) !== -1; });
  }
  function matchEquipFilter(eqId, filterVal) {
    if (!filterVal) return true;
    if (filterVal === '0') return eqId == null;
    return eqId === Number(filterVal);
  }

  /* 공개 */
  EFM.$ = $; EFM.$$ = $$; EFM.esc = esc; EFM.norm = norm; EFM.fmtNum = fmtNum;
  EFM.pad2 = pad2; EFM.todayLocal = todayLocal; EFM.serverToday = serverToday;
  EFM.daysFromToday = daysFromToday; EFM.shortTime = shortTime;
  EFM.debounce = debounce; EFM.isMobile = isMobile;
  EFM.statusBadge = statusBadge; EFM.workBadge = workBadge; EFM.inspectionInfo = inspectionInfo;
  EFM.getCategories = getCategories; EFM.catIcon = catIcon;
  EFM.defaultFieldsInfo = defaultFieldsInfo; EFM.getFieldsInfo = getFieldsInfo;
  EFM.builtinFields = builtinFields; EFM.customFields = customFields;
  EFM.visibleBuiltinFields = visibleBuiltinFields; EFM.visibleCustomFields = visibleCustomFields;
  EFM.builtinField = builtinField; EFM.builtinVisible = builtinVisible; EFM.builtinLabel = builtinLabel;
  EFM.applyFieldsInfo = applyFieldsInfo;
  EFM.toast = toast;
  EFM.openModal = openModal; EFM.closeModal = closeModal; EFM.setFormError = setFormError; EFM.openConfirm = openConfirm;
  EFM.copyText = copyText; EFM.fallbackCopy = fallbackCopy;
  EFM.fillSelect = fillSelect; EFM.treeOrder = treeOrder; EFM.descendantIds = descendantIds; EFM.emptyRow = emptyRow;
  EFM.equipMatches = equipMatches; EFM.partMatches = partMatches; EFM.logMatches = logMatches;
  EFM.matchEquipFilter = matchEquipFilter;
})(window.EFM);
