import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css';
import './globals.css';
import type {Metadata} from 'next';
import type {ReactNode} from 'react';

export const metadata: Metadata = {
  title: 'Olist에 묻기',
  description: '브라질 이커머스 데이터 Olist에 한국어로 묻고 SQL과 결과를 함께 봅니다.',
};

export default function Layout({children}: {children: ReactNode}) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
