import type {A2uiMessage} from './Answer';

export type Reply = {
  kind: 'answer' | 'clarify' | 'reject' | 'failed';
  dialog?: string | null;
  screen: A2uiMessage[];
};

const API = process.env.NEXT_PUBLIC_API ?? 'http://localhost:8000';

/** 서버가 꺼져 있으면 켜질 때까지 기다린다. */
export async function wake(): Promise<void> {
  const reply = await fetch(`${API}/health`);
  if (!reply.ok) throw new Error(`health ${reply.status}`);
}

/** 다시 보내도 같은 답이 오는 거절. `endsDialog`면 그 대화에서는 더 물을 수 없다. */
export class Refused extends Error {
  readonly endsDialog: boolean;

  constructor(message: string, endsDialog: boolean) {
    super(message);
    this.endsDialog = endsDialog;
  }
}

/** 답을 받는다. 서버가 거절하면 그 안내를, 연결되지 않으면 다시 물어보라는 안내를 낸다. */
export async function ask(question: string, dialog: string | null): Promise<Reply> {
  let reply: Response;
  try {
    reply = await fetch(`${API}/questions`, {
      method: 'POST',
      headers: {'content-type': 'application/json'},
      body: JSON.stringify({question, dialog}),
    });
  } catch {
    throw new Error('서버에서 답을 받지 못했습니다. 잠시 뒤에 다시 물어봐 주세요.');
  }
  if (reply.ok) return reply.json();
  const told = await reply.json().catch(() => null);
  if (typeof told?.detail === 'string') throw new Refused(told.detail, reply.status === 400);
  throw new Error('답을 받지 못했습니다. 잠시 뒤에 다시 물어봐 주세요.');
}
