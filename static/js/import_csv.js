/* =====================================================================
   전기 설비 관리 시스템 v1.2 — import_csv.js
   일괄 가져오기(AI·엑셀): 표준 양식 다운로드 · 사내 AI 변환 프롬프트 복사
   (설비 분류 목록을 동적으로 반영) · 파일/텍스트 입력 · 미리보기 검사 ·
   원자적 일괄 등록
   ===================================================================== */
(function (EFM) {
  'use strict';

  var state = EFM.state;
  var $ = EFM.$, $$ = EFM.$$, esc = EFM.esc;
  var toast = EFM.toast, api = EFM.api;

  var IMPORT_META = {
    equipment: {
      tab: '🏭 설비(변압기·판넬·콘센트)',
      placeholder: '설비코드,설비명,구분,상위설비코드,설치위치,전압,용량,정격전류,상태,최근점검일,차기점검일,비고\nSUB-01,제1변전실,변전실,,본관 지하 1층,22.9 kV,"수전 1,000 kVA",,정상,2026-11-20,2027-02-20,\nTR-01,변압기 TR-01,변압기,SUB-01,본관 지하 1층 변전실,22.9 kV / 380·220 V,"1,000 kVA",1차 25.2 A,정상,2026-11-20,2027-02-20,'
    },
    parts: {
      tab: '🔩 부속 부품·재고',
      placeholder: '부품명,품목,규격,연결설비코드,장착수량,예비재고,최소재고,보관위치,비고\nMCCB 3P 200A,차단기,정격 200A / 25kA / 3극,MDP-1,4,3,3,자재실 A-1,'
    },
    logs: {
      tab: '🛠 유지보수 이력',
      placeholder: '작업일,설비코드,작업구분,작업자,작업내용,사용부품명,사용수량,비고\n2026-12-15,TR-01,정기점검,김민수,변압기 외관 및 부싱 상태 점검. 이상 없음.,,0,'
    }
  };
  var IMPORT_COLUMNS = {
    equipment: [['code', '설비코드'], ['name', '설비명'], ['category', '구분'], ['parent_code', '상위설비코드'], ['status', '상태'], ['location', '설치위치']],
    parts: [['name', '부품명'], ['category', '품목'], ['spec', '규격'], ['equipment_code', '연결설비코드'], ['stock_qty', '예비재고'], ['min_stock', '최소재고']],
    logs: [['work_date', '작업일'], ['equipment_code', '설비코드'], ['work_type', '작업구분'], ['worker', '작업자'], ['description', '작업내용'], ['part_name', '사용부품명'], ['part_qty_used', '수량']]
  };
  var IMPORT_MODE_HINTS = {
    equipment: '설비코드가 설비의 고유 키입니다. 같은 설비코드가 이미 있으면 [수정]은 기존 설비를 이 값으로 바꾸고(빈 칸은 기존 값 유지), [건너뛰기]는 그대로 둡니다. 상위설비코드는 기존 설비코드와 이 파일 안의 설비코드 모두에서 자동으로 찾아 계층에 연결합니다(행 순서 무관). 구분 칸에는 현재 설비 분류 목록의 이름을 쓰면 되고, 목록에 없는 새 구분은 등록 시 새 분류로 자동 추가됩니다.',
    parts: '부품명+규격이 같으면 같은 부품으로 봅니다. [수정]은 재고·위치 등을 바꾸고(빈 칸은 기존 값 유지), [건너뛰기]는 기존 값을 유지합니다. 연결설비코드로 설비에 자동 연결합니다.',
    logs: '이력은 항상 새로 추가됩니다. [건너뛰기]는 기존 이력과 완전히 같은 행(작업일·설비·구분·작업자·내용)을 건너뜁니다. 사용부품명이 있으면 부품명으로 연결하고 사용수량만큼 재고를 차감합니다(아래 체크 해제 가능).'
  };
  var importState = { type: 'equipment', drafts: {}, preview: null, busy: false };

  /* v1.3 — 현재 설정된 설비 항목(표시 중 기본 + 사용자 항목)으로 가져오기 머리글을 만든다 */
  var BUILTIN_IMPORT_DEFAULTS = {
    location: ['설치위치', '설치위치'], voltage: ['전압', '전압'], capacity: ['용량', '용량'],
    current_rating: ['정격전류', '정격전류'], last_inspected: ['최근 점검일', '최근점검일'],
    next_inspection: ['차기 점검일', '차기점검일'], notes: ['비고', '비고']
  };
  function equipmentImportColumns() {
    var byKey = {};
    EFM.builtinFields().forEach(function (f) { byKey[f.key] = f; });
    function bcol(k) {
      var f = byKey[k];
      if (!f || f.visible === false) return null;
      var pair = BUILTIN_IMPORT_DEFAULTS[k];
      var dLabel = f.default_label || pair[0];
      var dHeader = f.import_header || pair[1];
      var header = (f.label && f.label !== dLabel) ? f.label : dHeader;
      return { internal: dHeader, header: header, kind: 'builtin', key: k };
    }
    var cols = [
      { internal: '설비코드', header: '설비코드', kind: 'core' },
      { internal: '설비명', header: '설비명', kind: 'core' },
      { internal: '구분', header: '구분', kind: 'core' },
      { internal: '상위설비코드', header: '상위설비코드', kind: 'core' }
    ];
    ['location', 'voltage', 'capacity', 'current_rating'].forEach(function (k) { var c = bcol(k); if (c) cols.push(c); });
    cols.push({ internal: '상태', header: '상태', kind: 'core' });
    ['last_inspected', 'next_inspection'].forEach(function (k) { var c = bcol(k); if (c) cols.push(c); });
    EFM.visibleCustomFields().forEach(function (f) {
      cols.push({ internal: 'cf::' + f.key, header: f.label, kind: 'custom', key: f.key, field: f });
    });
    var n = bcol('notes'); if (n) cols.push(n);
    return cols;
  }

  function equipmentPlaceholder() {
    var cols = equipmentImportColumns();
    var coreSample = { '설비코드': 'SUB-01', '설비명': '제1변전실', '구분': '변전실', '상위설비코드': '', '상태': '정상' };
    var builtinSample = { location: '본관 지하 1층', voltage: '22.9 kV', capacity: '수전 1,000 kVA', current_rating: '', last_inspected: '2026-11-20', next_inspection: '2027-02-20', notes: '' };
    var header = cols.map(function (c) { return c.header; }).join(',');
    var sample = cols.map(function (c) {
      if (c.kind === 'core') return coreSample[c.internal] || '';
      if (c.kind === 'builtin') return builtinSample[c.key] || '';
      var f = c.field;
      if (f.type === 'number') return '0';
      if (f.type === 'date') return '2026-01-01';
      if (f.type === 'select') return (f.options && f.options[0]) || '';
      return '예시값';
    }).join(',');
    return header + '\n' + sample;
  }

  function previewColumns(type) {
    if (type !== 'equipment') return IMPORT_COLUMNS[type] || [];
    var cols = [['code', '설비코드'], ['name', '설비명'], ['category', '구분'], ['parent_code', '상위설비코드'], ['status', '상태']];
    var byKey = {};
    EFM.builtinFields().forEach(function (f) { byKey[f.key] = f; });
    ['location', 'voltage', 'capacity', 'current_rating', 'last_inspected', 'next_inspection', 'notes'].forEach(function (k) {
      var f = byKey[k];
      if (!f || f.visible === false) return;
      cols.push([k, f.label]);
    });
    EFM.visibleCustomFields().forEach(function (f) { cols.push(['cf::' + f.key, f.label]); });
    return cols;
  }

  /* 사내 AI 변환 프롬프트 — v1.3: 설비 구분 목록 + 현재 표시 중인 항목만 동적으로 반영 */
  function buildImportPrompt(typ) {
    if (typ === 'parts') {
      return [
        '아래에 이어 붙일 회사 부품·재고 자료를, 전기 설비 관리 시스템에 한꺼번에 등록할 수 있도록 CSV로 변환해 줘.',
        '',
        '[출력 규칙]',
        '1. 결과는 ```csv 코드블록 하나에만 CSV로 출력해 줘. 설명 문장, 인사말, 주석은 쓰지 마.',
        '2. 첫 줄(머리글)은 아래와 똑같이, 정확한 순서와 이름으로 써 줘:',
        '부품명,품목,규격,연결설비코드,장착수량,예비재고,최소재고,보관위치,비고',
        '3. 한 행에 부품 1종. 값 안에 쉼표(,)가 있으면 큰따옴표("...")로 감싸 줘.',
        '4. 부품명: 필수. 예) MCCB 3P 50A, 누전차단기 ELCB 30A',
        '5. 품목: 차단기, 접촉기, 계전기, 퓨즈, 계측기, 보호장치, 표시등, 전선, 소모품, 부속품 중 가장 맞는 것.',
        '6. 규격: 정격·용량·극수·제조사 등 원문 그대로.',
        '7. 연결설비코드: 이 부품이 설치된 설비의 설비코드(이미 등록된 설비코드와 똑같이). 공용·예비 부품이면 비워 둬.',
        '8. 장착수량·예비재고·최소재고: 숫자만(단위 개 빼기). 모르면 0 또는 빈칸.',
        '9. 보관위치: 예) 자재실 A-1. 없으면 비워 둬.',
        '10. 비고: 메모. 없으면 비워 둬.',
        '11. 자료에 없는 내용은 절대 지어내지 마.',
        '',
        '[회사 부품·재고 자료]',
        '(여기에 회사 자료를 붙여넣으세요)'
      ].join('\n');
    }
    if (typ === 'logs') {
      return [
        '아래에 이어 붙일 회사 유지보수·점검 이력 자료를, 전기 설비 관리 시스템에 한꺼번에 등록할 수 있도록 CSV로 변환해 줘.',
        '',
        '[출력 규칙]',
        '1. 결과는 ```csv 코드블록 하나에만 CSV로 출력해 줘. 설명 문장, 인사말, 주석은 쓰지 마.',
        '2. 첫 줄(머리글)은 아래와 똑같이, 정확한 순서와 이름으로 써 줘:',
        '작업일,설비코드,작업구분,작업자,작업내용,사용부품명,사용수량,비고',
        '3. 한 행에 작업 1건. 값 안에 쉼표(,)나 줄바꿈이 있으면 큰따옴표("...")로 감싸 줘.',
        '4. 작업일: YYYY-MM-DD 형식. 예) 2026-12-15',
        '5. 설비코드: 작업한 설비의 설비코드(이미 등록된 설비코드와 똑같이). 특정 설비가 없으면 비워 둬.',
        '6. 작업구분: 다음 중 하나만: 정기점검, 부품교체, 고장수리, 예방정비, 측정시험',
        '7. 작업자: 이름. 없으면 비워 둬.',
        '8. 작업내용: 필수. 한 줄로 간단히.',
        '9. 사용부품명: 사용한 부품이 있으면 이미 등록된 부품명과 똑같이. 없으면 비워 둬.',
        '10. 사용수량: 숫자만. 부품이 없으면 0 또는 빈칸.',
        '11. 비고: 메모. 없으면 빈칸.',
        '12. 자료에 없는 내용은 절대 지어내지 마.',
        '',
        '[회사 유지보수·이력 자료]',
        '(여기에 회사 자료를 붙여넣으세요)'
      ].join('\n');
    }
    var cats = EFM.getCategories();
    var cols = equipmentImportColumns();
    var rules = [];
    var num = 4;
    rules.push('1. 결과는 ```csv 코드블록 하나에만 CSV로 출력해 줘. 설명 문장, 인사말, 주석은 쓰지 마.');
    rules.push('2. 첫 줄(머리글)은 아래와 똑같이, 정확한 순서와 이름으로 써 줘:');
    rules.push(cols.map(function (c) { return c.header; }).join(','));
    rules.push('3. 한 행에 설비 1대. 값 안에 쉼표(,)가 있으면 반드시 큰따옴표("...")로 감싸 줘.');
    var desc = {
      '설비코드': '자료에 코드가 있으면 그대로 쓰고, 없으면 영문 대문자·숫자·하이픈으로 짧고 겹치지 않게 만들어 줘. 예) TR-01, MDP-1, SDP-1A',
      '설비명': '필수. 예) 변압기 TR-01, 사무실 분전반',
      '구분': '다음 중 하나만: ' + cats.join(', ') + ' (수전실·배전실은 변전실, 분전반·콘센트·조명 회로는 서브판넬로. 목록에 딱 맞는 것이 없으면 새 분류 이름을 그대로 써도 되며, 등록 시 새 분류로 자동 추가됩니다)',
      '상위설비코드': '이 설비를 담고 있는 상위 설비의 설비코드. 예) 변압기·메인판넬의 상위=변전실 코드, 서브판넬의 상위=메인판넬 코드. 최상위 설비(변전실 등)는 비워 두고, 상위 설비도 이 CSV에 같은 설비코드로 함께 포함해 줘.',
      '상태': '다음 중 하나만: 정상, 점검필요, 고장, 대기. 자료에 없으면 정상.',
      '설치위치': '예) 본관 지하 1층 전기실. 없으면 비워 둬.',
      '전압': '자료의 단위 그대로. 예) 22.9 kV, 380/220 V. 없으면 비워 둬.',
      '용량': '자료의 단위 그대로. 예) 1,000 kVA. 없으면 비워 둬.',
      '정격전류': '자료의 단위 그대로. 예) 1,200 A. 없으면 비워 둬.',
      '최근점검일': 'YYYY-MM-DD 형식. 모르면 비워 둬.',
      '차기점검일': 'YYYY-MM-DD 형식. 모르면 비워 둬.',
      '비고': '특이사항·메모. 없으면 비워 둬.'
    };
    cols.forEach(function (c) {
      if (c.kind === 'custom') {
        var f = c.field;
        var tip;
        if (f.type === 'number') tip = '숫자만. 없으면 비워 둬.';
        else if (f.type === 'date') tip = 'YYYY-MM-DD 형식. 모르면 비워 둬.';
        else if (f.type === 'select') tip = '다음 중 하나만: ' + (f.options || []).join(', ') + '. 해당 없으면 비워 둬.';
        else tip = '자유롭게 입력. 자료에 없으면 비워 둬.';
        rules.push((num++) + '. ' + c.header + ': ' + tip);
      } else if (desc[c.internal]) {
        rules.push((num++) + '. ' + c.header + ': ' + desc[c.internal]);
      }
    });
    rules.push((num++) + '. 자료에 없는 내용은 절대 지어내지 마.');
    return ['아래에 이어 붙일 회사 설비 자료를, 전기 설비 관리 시스템에 한꺼번에 등록할 수 있도록 CSV로 변환해 줘.',
      '', '[출력 규칙]'].concat(rules).concat(['', '[회사 설비 자료]', '(여기에 회사 자료를 붙여넣으세요)']).join('\n');
  }

  function importModalHtml() {
    return '<p class="modal-desc">회사 엑셀·메모·표 자료를 사내 AI(Gemini·ChatGPT·Claude)로 변환하거나 엑셀 CSV로 만들어 <b>한꺼번에</b> 등록하는 틀입니다. ① 양식·프롬프트 준비 → ② 파일 선택 또는 붙여넣기 → ③ 미리보기 검사 → 일괄 등록 순서로 진행하세요.</p>' +
      '<div id="impNoEdit" class="imp-noedit hidden">🔒 현재 읽기 전용 상태입니다. 편집 잠금을 해제하면 일괄 등록을 실행할 수 있습니다. (미리보기 검사는 가능)</div>' +
      '<div class="imp-tabs" id="impTabs">' +
        Object.keys(IMPORT_META).map(function (t) {
          return '<button type="button" class="imp-tab" data-imp-type="' + t + '">' + IMPORT_META[t].tab + '</button>';
        }).join('') +
      '</div>' +
      '<div class="imp-step">' +
        '<div class="imp-step-title"><span class="step-num">1</span> 양식 준비 · 사내 AI 변환</div>' +
        '<div class="imp-row">' +
          '<a class="btn btn-sm" id="impTemplateLink" href="/api/import/template?type=equipment" download>⬇ 표준 CSV 양식 다운로드</a>' +
          '<button type="button" class="btn btn-sm btn-primary" id="impPromptBtn">🤖 사내 AI(Gemini/Claude) 변환 프롬프트 복사</button>' +
        '</div>' +
        '<div class="imp-hint">회사 자료(엑셀·메모·표)를 프롬프트 맨 아래에 그대로 붙여넣어 Gemini/ChatGPT/Claude에 물어보세요. AI가 <b>```csv 코드블록</b>으로 바꿔 주면 그 결과를 그대로 복사해 아래 2단계에 붙여넣으면 됩니다. 엑셀 파일은 [표준 CSV 양식 다운로드]로 받은 양식을 엑셀에서 채워 CSV(UTF-8)로 저장해 올려도 됩니다.</div>' +
        '<details style="margin-top:8px"><summary style="cursor:pointer; font-size:12px; color:var(--muted)">프롬프트 내용 미리보기</summary><div class="imp-prompt-preview" id="impPromptPreview"></div></details>' +
      '</div>' +
      '<div class="imp-step">' +
        '<div class="imp-step-title"><span class="step-num">2</span> CSV 파일 선택 또는 텍스트 붙여넣기</div>' +
        '<div class="imp-row">' +
          '<input type="file" id="impFile" accept=".csv,.txt,text/csv,text/plain">' +
          '<span class="imp-or">또는 아래에 AI 변환 결과를 그대로 붙여넣기 (```csv 코드블록 포함 가능 · 엑셀 복사 붙여넣기의 탭 구분도 가능)</span>' +
        '</div>' +
        '<textarea id="impText" class="imp-textarea" spellcheck="false"></textarea>' +
        '<div class="imp-opts">' +
          '<label class="chk">중복(같은 코드·품목) 처리: <select id="impMode" class="select"><option value="upsert">기존 항목 수정(업서트)</option><option value="skip">기존 항목 건너뛰기</option></select></label>' +
          '<label class="chk hidden" id="impDeductWrap"><input type="checkbox" id="impDeduct" checked> 사용 부품 재고 차감</label>' +
        '</div>' +
        '<div class="imp-hint" id="impModeHint"></div>' +
      '</div>' +
      '<div class="imp-step">' +
        '<div class="imp-step-title"><span class="step-num">3</span> 미리보기 검사 → 일괄 등록</div>' +
        '<div class="imp-row">' +
          '<button type="button" class="btn" id="impPreviewBtn">🔍 미리보기 검사</button>' +
          '<button type="button" class="btn btn-primary" id="impCommitBtn" disabled>✅ 일괄 등록 실행</button>' +
          '<span class="muted" id="impStatus" style="font-size:12px"></span>' +
        '</div>' +
        '<div id="impResultArea" style="margin-top:9px"></div>' +
      '</div>';
  }

  function invalidateImportPreview() {
    importState.preview = null;
    var commit = $('#impCommitBtn'); if (commit) commit.disabled = true;
    var area = $('#impResultArea'); if (area) area.innerHTML = '';
    var st = $('#impStatus'); if (st) st.textContent = '';
  }

  function setImportTab(type) {
    var old = importState.type;
    var ta = $('#impText');
    if (ta) importState.drafts[old] = ta.value;
    importState.type = type;
    $$('#impTabs .imp-tab').forEach(function (b) { b.classList.toggle('active', b.dataset.impType === type); });
    var link = $('#impTemplateLink');
    if (link) link.setAttribute('href', '/api/import/template?type=' + type);
    var pv = $('#impPromptPreview'); if (pv) pv.textContent = buildImportPrompt(type);
    if (ta) { ta.placeholder = type === 'equipment' ? equipmentPlaceholder() : IMPORT_META[type].placeholder; ta.value = importState.drafts[type] || ''; }
    var f = $('#impFile'); if (f) f.value = '';
    var dw = $('#impDeductWrap'); if (dw) dw.classList.toggle('hidden', type !== 'logs');
    var mh = $('#impModeHint'); if (mh) mh.textContent = IMPORT_MODE_HINTS[type];
    var noEdit = $('#impNoEdit'); if (noEdit) noEdit.classList.toggle('hidden', !EFM.isEditLocked());
    invalidateImportPreview();
  }

  function openImportModal() {
    if (!EFM.ensureEditable()) return;
    importState = { type: 'equipment', drafts: {}, preview: null, busy: false };
    EFM.openModal('📥 일괄 가져오기 (AI · 엑셀)', importModalHtml(), { xl: true });
    $$('#impTabs .imp-tab').forEach(function (b) {
      b.addEventListener('click', function () { if (importState.busy) return; setImportTab(b.dataset.impType); });
    });
    $('#impPromptBtn').addEventListener('click', function () {
      var prompt = buildImportPrompt(importState.type);
      EFM.copyText(prompt).then(function (ok) {
        toast(ok ? 'AI 변환 프롬프트가 복사되었습니다. 사내 AI에 붙여넣고 회사 자료를 이어 붙이세요.' : '복사에 실패했습니다. 프롬프트 미리보기 내용을 직접 복사해 주세요.', ok ? 'ok' : 'err');
      });
    });
    $('#impFile').addEventListener('change', function () {
      var f = this.files && this.files[0]; if (!f) return;
      var reader = new FileReader();
      reader.onload = function () {
        var buf = reader.result, text = '';
        try { text = new TextDecoder('utf-8', { fatal: true }).decode(buf); }
        catch (e1) {
          try { text = new TextDecoder('euc-kr').decode(buf); }
          catch (e2) { text = new TextDecoder('utf-8').decode(buf); }
        }
        $('#impText').value = String(text || '').replace(/^\ufeff/, '');
        invalidateImportPreview();
        toast(f.name + ' 파일을 불러왔습니다. [미리보기 검사]를 눌러 주세요.', 'info');
      };
      reader.readAsArrayBuffer(f);
    });
    $('#impText').addEventListener('input', EFM.debounce(invalidateImportPreview, 120));
    $('#impMode').addEventListener('change', invalidateImportPreview);
    $('#impDeduct').addEventListener('change', invalidateImportPreview);
    $('#impPreviewBtn').addEventListener('click', runImportPreview);
    $('#impCommitBtn').addEventListener('click', runImportCommit);
    setImportTab('equipment');
  }

  function importBody(dryRun) {
    return {
      type: importState.type,
      csv_text: $('#impText').value,
      mode: $('#impMode').value,
      dry_run: !!dryRun,
      deduct_stock: $('#impDeduct') ? $('#impDeduct').checked : true
    };
  }

  function runImportPreview() {
    var text = $('#impText').value;
    if (!text.trim()) { toast('CSV 파일을 선택하거나 AI 변환 결과를 붙여넣어 주세요.', 'err'); try { $('#impText').focus(); } catch (e) {} return; }
    var btn = $('#impPreviewBtn'); btn.disabled = true; btn.textContent = '검사 중…';
    $('#impStatus').textContent = '';
    api('/api/import/csv', { method: 'POST', body: importBody(true) }).then(function (res) {
      importState.preview = res;
      renderImportPreview(res, true);
    }).catch(function (err) {
      importState.preview = null;
      var area = $('#impResultArea'); if (area) area.innerHTML = '<div class="imp-result bad">⚠ ' + esc(err.message) + '</div>';
      var commit = $('#impCommitBtn'); if (commit) commit.disabled = true;
    }).then(function () {
      btn.disabled = false; btn.textContent = '🔍 미리보기 검사';
    });
  }

  function renderImportPreview(res, isPreview) {
    var area = $('#impResultArea'); if (!area) return;
    var html = '';
    if (isPreview) {
      html += '<div class="imp-summary">' +
        '<div class="imp-stat ins"><b>' + res.to_insert + '</b><span>신규 등록</span></div>' +
        '<div class="imp-stat upd"><b>' + res.to_update + '</b><span>기존 수정</span></div>' +
        '<div class="imp-stat skp"><b>' + res.to_skip + '</b><span>건너뜀</span></div>' +
        '<div class="imp-stat err"><b>' + res.error_count + '</b><span>오류 행</span></div>' +
      '</div>';
    }
    var msgs = [];
    var newCats = res.new_categories || [];
    if (isPreview && newCats.length) {
      msgs.push('<div class="imp-msg warn"><span class="rowtag">분류</span><span><b>새 분류</b> · ' + esc(newCats.join(', ')) + ' — 등록 실행 시 설비 분류 목록에 자동 추가됩니다.</span></div>');
    }
    (res.errors || []).forEach(function (e) {
      msgs.push('<div class="imp-msg err"><span class="rowtag">' + e.row + '행</span><span><b>오류</b> · ' + esc(e.message) + '</span></div>');
    });
    (res.warnings || []).forEach(function (w) {
      msgs.push('<div class="imp-msg warn"><span class="rowtag">' + w.row + '행</span><span><b>주의</b> · ' + esc(w.message) + '</span></div>');
    });
    if (msgs.length) html += '<div class="imp-msgs">' + msgs.join('') + '</div>';
    var cols = previewColumns(res.type);
    var items = res.preview || [];
    var actLabel = { insert: '신규', update: '수정', skip: '건너뜀', error: '오류' };
    if (items.length) {
      html += '<div class="imp-preview-wrap"><table class="imp-preview-table"><thead><tr><th>행</th><th>처리</th>' +
        cols.map(function (c) { return '<th>' + esc(c[1]) + '</th>'; }).join('') + '</tr></thead><tbody>';
      items.forEach(function (it) {
        if (it.action === 'error') {
          html += '<tr><td class="mono">' + it.row + '</td><td><span class="imp-act error">오류</span></td><td colspan="' + cols.length + '" style="color:#fecaca">' + esc(it.message || '') + '</td></tr>';
        } else {
          html += '<tr><td class="mono">' + it.row + '</td><td><span class="imp-act ' + it.action + '">' + (actLabel[it.action] || it.action) + '</span></td>' +
            cols.map(function (c) { return '<td>' + esc(it[c[0]] == null ? '' : it[c[0]]) + '</td>'; }).join('') + '</tr>';
        }
      });
      html += '</tbody></table></div>';
      if (res.preview_truncated) html += '<div class="imp-empty">… 전체 ' + res.preview_total + '행 중 앞 ' + items.length + '행만 표시합니다.</div>';
    } else if (isPreview) {
      html += '<div class="imp-empty">표시할 행이 없습니다.</div>';
    }
    area.innerHTML = html;
    var valid = (res.to_insert + res.to_update);
    var commit = $('#impCommitBtn');
    var status = $('#impStatus');
    if (isPreview && commit && status) {
      commit.disabled = !(valid > 0);
      if (valid > 0) {
        var msg = '검사 통과: 신규 ' + res.to_insert + '건 + 수정 ' + res.to_update + '건 = ' + valid + '건을 등록할 수 있습니다.';
        if (res.error_count) msg += ' (오류 ' + res.error_count + '행은 제외됩니다)';
        status.textContent = msg;
      } else {
        status.textContent = '등록할 수 있는 유효한 행이 없습니다. 오류 메시지를 확인하세요.';
      }
    }
  }

  function runImportCommit() {
    if (!importState.preview) { toast('먼저 [미리보기 검사]를 실행하세요.', 'err'); return; }
    if (EFM.isEditLocked()) { EFM.openLockModal('unlock'); return; }
    var body = importBody(false);
    importState.busy = true;
    var btn = $('#impCommitBtn'); btn.disabled = true; btn.textContent = '등록 중…';
    var pbtn = $('#impPreviewBtn'); pbtn.disabled = true;
    api('/api/import/csv', { method: 'POST', body: body }).then(function (res) {
      importState.busy = false; importState.preview = null;
      renderImportPreview(res, false);
      var area = $('#impResultArea');
      var okMsg = '✅ 등록 완료 — 신규 ' + res.inserted + '건 · 수정 ' + res.updated + '건 · 건너뜀 ' + res.skipped + '건 · 오류 ' + res.error_count + '건' + (res.error_count ? ' (오류 행은 등록되지 않았습니다)' : '');
      area.insertAdjacentHTML('afterbegin', '<div class="imp-result' + (res.error_count ? ' bad' : '') + '">' + esc(okMsg) + '</div>');
      if (res.categories_added && res.categories_added.length) {
        area.insertAdjacentHTML('afterbegin', '<div class="imp-result">🏷️ 새 설비 분류가 추가되었습니다: ' + esc(res.categories_added.join(', ')) + '</div>');
      }
      $('#impStatus').textContent = '등록이 완료되어 목록을 새로 불러왔습니다. 계속하려면 다시 미리보기 검사를 실행하세요.';
      btn.textContent = '✅ 일괄 등록 실행';
      btn.disabled = true;
      toast('일괄 등록 완료: 신규 ' + res.inserted + '건 · 수정 ' + res.updated + '건' + (res.error_count ? ' · 오류 ' + res.error_count + '건' : ''));
      state.expandedInit = false;
      EFM.refreshAll(true);
    }).catch(function (err) {
      importState.busy = false;
      btn.textContent = '✅ 일괄 등록 실행';
      btn.disabled = false;
      var area = $('#impResultArea');
      if (area) area.insertAdjacentHTML('afterbegin', '<div class="imp-result bad">⚠ ' + esc(err.message) + '</div>');
    }).then(function () {
      pbtn.disabled = false;
    });
  }

  EFM.buildImportPrompt = buildImportPrompt;
  EFM.openImportModal = openImportModal;
})(window.EFM);
