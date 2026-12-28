import {EXAMPLES} from '@/examples/examples';
import type {Reply} from './api';

export type Turn = {question: string; reply?: Reply; error?: string; refused?: boolean};
export type Session = {id: string; title: string; turns: Turn[]; dialog: string | null; closed: boolean};

const KEY = 'olist-sessions';
const KEPT = 20;

export function load(): Session[] {
  try {
    return (JSON.parse(localStorage.getItem(KEY) ?? '[]') as Session[]).map(renewed);
  } catch {
    return [];
  }
}

/** 이어 묻지 않은 예시 대화면 답을 지금 화면에 든 것으로 바꾼다. 저장된 답은 화면이 바뀌면 그리지 못할 수 있다. */
function renewed(session: Session): Session {
  const [turn, ...rest] = session.turns;
  const example = EXAMPLES.find(one => one.question === turn?.question);
  if (!turn?.reply || !example || rest.length > 0) return session;
  return {...session, turns: [{...turn, reply: example.reply}], dialog: example.reply.dialog ?? null};
}

/** 저장 공간이 모자라면 오래된 대화부터 뺀다. */
export function save(sessions: Session[]): void {
  for (let kept = Math.min(sessions.length, KEPT); kept >= 0; kept--) {
    try {
      localStorage.setItem(KEY, JSON.stringify(sessions.slice(0, kept)));
      return;
    } catch {
      continue;
    }
  }
}
