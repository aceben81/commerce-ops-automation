'use strict';
const $ = id => document.getElementById(id);
const labels = {
  unshipped: '송장 미등록', pickup: '미집하', delayed: '배송 지연', reviews: '수동 확인',
  stockout: '품절', low: '품절 임박', overstock: '과재고', reorder: '발주 추천'
};
const actions = {
  unshipped: '출고 준비와 송장 등록 여부를 확인하세요.', pickup: '택배 인계와 집하 기록을 확인하세요.',
  delayed: '택배사 배송 진행 상황을 확인하세요.', reviews: '취소와 배송 이력을 대조한 뒤 사람이 판단하세요.',
  stockout: '가용 재고와 입고 일정을 확인하세요.', low: '입고 일정과 발주 추천을 검토하세요.',
  overstock: '최근 판매량과 재고 운용을 검토하세요.', reorder: '추천 수량을 검토하세요. 실제 발주는 사람이 승인해야 합니다.'
};
const channels = {smartstore: '스마트스토어', coupang: '쿠팡', manual: '수기 주문', mock: '모의 채널'};
let data, tab = 'ops';
const selections = {};

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error('조회 실패');
  return response.json();
}
function node(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}
function elapsed(row, key) {
  const basis = {unshipped: '주문 후', pickup: '송장 발급 후', delayed: '마지막 변화 후', reviews: '주문 후'};
  return basis[key] + ' ' + (row.days_waiting ?? row.days_stalled) + '일';
}
function reason(row, key) {
  return row.reason || {
    unshipped: '주문 후 ' + data.thresholds.unshipped + '일 이상 송장 미등록',
    pickup: '송장 발급 후 ' + data.thresholds.pickup + '일 이상 미집하',
    delayed: '마지막 변화 후 ' + data.thresholds.delayed + '일 이상 배송 정체'
  }[key];
}
function showList(key, focus = false) {
  selections[tab] = key;
  $('list-title').textContent = labels[key] + ' 목록';
  $('action').textContent = actions[key];
  $('list').replaceChildren();
  const stock = tab === 'stock';
  const heading = node('div', '');
  heading.className = 'row columns';
  for (const text of stock ? ['상품', '현재고 · 입고 예정', '추천 수량 · 판매량'] : ['채널 · 주문번호', '경과시간', '사유']) {
    heading.append(node('strong', text));
  }
  $('list').append(heading);
  const rows = data.groups[key];
  if (!rows.length) $('list').append(node('p', '현재 확인할 항목이 없습니다.'));
  for (const row of rows) {
    const item = node('div', '');
    item.className = 'row';
    if (stock) {
      item.append(node('strong', row.name + ' · ' + row.sku),
        node('span', '재고 ' + row.stock + '개 · 입고 예정 ' + row.incoming + '개'),
        node('span', '발주 추천 ' + row.reorder_qty + '개 · 일평균 판매 ' + row.avg_daily_sales + '개'));
    } else {
      item.append(node('strong', (channels[row.channel] || row.channel) + ' · ' + row.channel_order_id),
        node('span', elapsed(row, key)), node('span', reason(row, key)));
    }
    $('list').append(item);
  }
  document.querySelectorAll('#cards button').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.key === key));
  });
  if (focus) $('list-title').focus({preventScroll: true});
}
function render() {
  const keys = tab === 'stock' ? ['stockout', 'low', 'overstock', 'reorder'] : ['unshipped', 'pickup', 'delayed', 'reviews'];
  $('cards').replaceChildren();
  for (const key of keys) {
    const button = node('button', labels[key]);
    button.type = 'button';
    button.dataset.key = key;
    button.className = data.counts[key] ? 'urgent' : 'clear';
    button.append(node('strong', data.counts[key] + (tab === 'stock' ? '개 상품' : '건')),
      node('small', data.counts[key] ? '확인 필요' : '확인 항목 없음'));
    button.addEventListener('click', event => showList(key, event.detail === 0));
    $('cards').append(button);
  }
  showList(selections[tab] || keys.find(key => data.counts[key] > 0) || keys[0]);
}
function setTab(next) {
  tab = next;
  document.querySelectorAll('[data-tab]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.tab === tab));
  });
  $('assistant').hidden = tab !== 'assistant';
  $('work').hidden = tab === 'assistant';
  if (data && tab !== 'assistant') render();
}
function formatTime(value) {
  return value.replace('T', ' ').replace('+09:00', '') + '\u00a0KST';
}
function applySnapshot(snapshot) {
  data = snapshot;
  $('page-title').textContent = data.fixed_time ? '운영 현황' : '오늘의 운영';
  $('meta').textContent = formatTime(data.now);
  $('data-mode').textContent = '읽기 전용 · ' + data.data_mode;
  $('status').textContent = '';
  $('retry').hidden = true;
  if (tab !== 'assistant') render();
}
async function load() {
  $('status').textContent = '업무 목록을 불러오는 중…';
  $('retry').hidden = true;
  $('cards').replaceChildren();
  $('list').replaceChildren();
  $('list-title').textContent = '처리 목록';
  $('action').textContent = '';
  data = null;
  try {
    applySnapshot(await request('/dashboard/data'));
  } catch {
    $('status').textContent = '목록을 불러오지 못했습니다. 다시 조회해 주세요.';
    $('retry').hidden = false;
  }
}
function questionKeys(question) {
  // Exact supported recommendations; unsupported free text never receives guessed numbers.
  return new Map([
    ['미출고 주문 몇 건이야?', ['unshipped']],
    ['배송 지연된 주문 있어?', ['pickup', 'delayed']],
    ['발주해야 할 상품 알려줘', ['reorder']]
  ]).get(question.trim());
}
async function submitQuestion(event) {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question) return;
  $('ask-button').disabled = true;
  $('answer').textContent = '조회 도구를 확인하는 중…';
  try {
    const result = await request('/dashboard/ask', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({question})
    });
    $('answer').textContent = result.answer + '\n\n사용 도구: ' + (result.tools_called.join(', ') || '없음') +
      '\n지연시간: ' + result.latency_ms + 'ms · 모드: ' + result.mode;
    const keys = questionKeys(question);
    if (!keys) {
      $('answer').append(node('p', '이 질문의 실제 집계 연결은 지원하지 않습니다. 업무 탭에서 확인하세요.'));
    } else {
      try {
        const snapshot = await request('/dashboard/data');
        applySnapshot(snapshot);
        $('answer').append(node('p', '실제 조회 기준: ' + formatTime(snapshot.now)));
        for (const key of keys) {
          $('answer').append(node('p', labels[key] + ': ' + snapshot.counts[key] + (key === 'reorder' ? '개 상품' : '건')));
          const link = node('button', labels[key] + ' 목록 보기');
          link.type = 'button';
          link.addEventListener('click', () => {
            selections[key === 'reorder' ? 'stock' : 'ops'] = key;
            setTab(key === 'reorder' ? 'stock' : 'ops');
            $('list-title').focus();
          });
          $('answer').append(link);
        }
      } catch {
        $('answer').append(node('p', '실제 집계 조회에 실패했습니다. 숫자는 표시하지 않습니다. 다시 질문해 주세요.'));
      }
    }
  } catch {
    $('answer').textContent = '질문을 조회하지 못했습니다. 질문 조회 버튼으로 다시 시도해 주세요.';
  } finally {
    $('ask-button').disabled = false;
  }
}
document.querySelectorAll('[data-tab]').forEach(button => button.addEventListener('click', () => setTab(button.dataset.tab)));
$('retry').addEventListener('click', load);
document.querySelectorAll('.suggestions button').forEach(button => button.addEventListener('click', () => {
  $('question').value = button.textContent;
  $('question').focus();
}));
$('ask-form').addEventListener('submit', submitQuestion);
load();
