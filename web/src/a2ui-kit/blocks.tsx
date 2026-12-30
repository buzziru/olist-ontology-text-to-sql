"use client";

import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import { AlertTriangle, Check, Copy, Info } from "lucide-react";
import { highlight } from "sugar-high";
import { Figure } from "./change";
import { Accordion as UIAccordion, AccordionContent, AccordionItem, AccordionTrigger } from "./ui/accordion";
import { cn } from "./utils";

export function StatGroup({ items }: { items: { label: string; value: unknown; unit: string; signed: boolean }[] }) {
  return (
    <div className="a2-card w-full min-w-0 overflow-hidden">
      <div className="grid grid-cols-[repeat(auto-fit,minmax(180px,1fr))] gap-px bg-(--a2-line)">
        {items.map((it) => (
          <div key={it.label} className="flex min-w-0 flex-col gap-1.5 bg-(--a2-surface) px-4 py-3.5">
            <span className="text-[13px] font-medium wrap-anywhere text-muted-foreground">{it.label}</span>
            <span className="text-[30px] leading-[1.15] font-semibold tracking-tight">
              <Figure value={it.value} signed={it.signed}>
                <span className="ml-1 text-[16px] font-medium tracking-normal">{it.unit}</span>
              </Figure>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

const ALERT = {
  info: { icon: Info, cls: "border-sky-400/20 bg-sky-400/[0.06]", ic: "text-sky-600 dark:text-sky-300" },
  warning: {
    icon: AlertTriangle,
    cls: "border-amber-400/25 bg-amber-400/[0.07]",
    ic: "text-amber-600 dark:text-amber-300",
  },
} as const;

export function Alert({
  tone,
  title,
  message,
}: {
  tone: keyof typeof ALERT;
  title: string;
  message: string;
}) {
  const a = ALERT[tone];
  const Icon = a.icon;
  return (
    <div role="status" className={cn("flex w-full min-w-0 gap-3 rounded-[12px] border px-3.5 py-3", a.cls)}>
      <Icon className={cn("mt-1 size-4 flex-none", a.ic)} />
      <div className="min-w-0">
        <p className="text-[15px] leading-snug font-semibold">{title}</p>
        <p className="mt-1 text-[14px] leading-relaxed">{message}</p>
      </div>
    </div>
  );
}

export function Accordion({ items }: { items: { title: string; child: ReactNode }[] }) {
  return (
    <UIAccordion type="multiple" className="a2-card w-full min-w-0">
      {items.map((it) => (
        <AccordionItem key={it.title} value={it.title} className="border-(--a2-line) px-4 last:border-b-0">
          <AccordionTrigger className="text-[13.5px] font-medium hover:no-underline">
            {it.title}
          </AccordionTrigger>
          <AccordionContent>{it.child}</AccordionContent>
        </AccordionItem>
      ))}
    </UIAccordion>
  );
}

export function CodeBlock({ code, language }: { code: string; language: string }) {
  const [copied, setCopied] = useState(false);
  const html = useMemo(() => highlight(code), [code]);
  return (
    <figure className="w-full min-w-0 overflow-hidden rounded-[10px] border border-(--a2-line)">
      <figcaption className="flex items-center justify-between border-b border-(--a2-line) px-3.5 py-1.5 text-[12px] text-muted-foreground">
        {language}
        <button
          onClick={() => {
            void navigator.clipboard?.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 1200);
          }}
          className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 transition hover:text-foreground"
        >
          {copied ? <Check className="size-3" /> : <Copy className="size-3" />}
          {copied ? "복사했습니다" : "복사"}
        </button>
      </figcaption>
      <pre className="a2-code max-h-80 overflow-auto px-4 py-3 font-mono text-[12.5px] leading-[1.6]">
        <code dangerouslySetInnerHTML={{ __html: html }} />
      </pre>
    </figure>
  );
}
