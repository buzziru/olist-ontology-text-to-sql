'use client';

import {A2uiSurface} from '@a2ui/react';
import {MessageProcessor} from '@a2ui/web_core';
import {useEffect, useMemo, useRef} from 'react';
import {catalog} from '@/catalog/catalog';

type Processable = Parameters<MessageProcessor<never>['processMessages']>[0];
export type A2uiMessage = Extract<Processable, readonly unknown[]>[number];

/** 서버가 보낸 A2UI 메시지를 그린다. 버튼으로 고른 말은 `onAsk`로 나온다. */
export function Answer({screen, onAsk}: {screen: A2uiMessage[]; onAsk?: (question: string) => void}) {
  const latest = useRef(onAsk);
  useEffect(() => {
    latest.current = onAsk;
  }, [onAsk]);
  const surfaces = useMemo(() => {
    const processor = new MessageProcessor([catalog], action => {
      if (action.name === 'ask') latest.current?.(String(action.context.question ?? ''));
    });
    try {
      processor.processMessages(screen);
    } catch (error) {
      console.error(error);
      return [];
    }
    return Array.from(processor.model.surfacesMap.values());
  }, [screen]);
  if (surfaces.length === 0) return <p>이 답은 화면에 보일 수 없습니다. 새 대화에서 다시 물어봐 주세요.</p>;
  return surfaces.map(surface => <A2uiSurface key={surface.id} surface={surface} />);
}
