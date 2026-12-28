import type {Reply} from '@/chat/api';
import saved from './saved.json';

export type Example = {question: string; reply: Reply};

/** `scripts/save_examples.py`가 서버에서 받아 둔 답. 서버가 꺼져 있어도 보인다. */
export const EXAMPLES = saved as unknown as Example[];
