import type {Reply} from './api';

export type Turn = {question: string; reply?: Reply; error?: string; refused?: boolean};
export type Session = {id: string; title: string; turns: Turn[]; dialog: string | null; closed: boolean};

const KEY = 'olist-sessions';
const KEPT = 20;

export function load(): Session[] {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? '[]');
  } catch {
    return [];
  }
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
