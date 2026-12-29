import assert from 'node:assert/strict';
import {test} from 'node:test';
import {ask, Refused} from './api.ts';

const answers = (status: number, body: unknown) => {
  globalThis.fetch = async () => new Response(JSON.stringify(body), {status});
};

test('앞 대화를 이어갈 수 없으면 대화를 끝낸다', async () => {
  answers(400, {detail: '새로 물어봐 주세요.'});
  await assert.rejects(ask('질문', '대화'), error => error instanceof Refused && error.endsDialog);
});

test('질문 수를 다 쓰면 대화는 남긴다', async () => {
  answers(429, {detail: '모두 썼습니다.'});
  await assert.rejects(ask('질문', '대화'), error => error instanceof Refused && !error.endsDialog);
});

test('서버 오류는 다시 물을 수 있다', async () => {
  answers(500, {detail: [{msg: '오류'}]});
  await assert.rejects(ask('질문', null), error => !(error instanceof Refused));
});
