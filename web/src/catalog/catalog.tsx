import {createComponentImplementation} from '@a2ui/react';
import {Catalog} from '@a2ui/web_core';
import {CommonSchemas} from '@a2ui/web_core/v1_0';
import {Fragment, useState} from 'react';
import {z} from 'zod';
import {Accordion, Alert, CodeBlock, StatGroup} from '@/a2ui-kit/blocks';
import {BarChart, Heatmap, LineChart, PairedBars, PartBars, Sparkline, StackedBars, Waterfall} from '@/a2ui-kit/charts';
import {Donut} from '@/a2ui-kit/donut';
import {Ratings} from '@/a2ui-kit/ratings';
import {Rings} from '@/a2ui-kit/rings';
import {DataTable} from '@/a2ui-kit/table';

/** `src/text_to_sql/screen.py`의 `CATALOG`와 같아야 한다. */
const ID = 'https://github.com/buzziru/olist-ontology-text-to-sql/web/catalog/v1';

const cell = z.union([z.string(), z.number(), z.boolean(), z.null()]);
const chart = z.object({
  title: z.string(),
  unit: z.string(),
  data: z.array(z.object({x: z.string(), y: z.number().nullable(), series: z.string().optional()})),
});

const mean = z.object({label: z.string(), value: z.number()}).optional();

const series = z.object({
  title: z.string(),
  subtitle: z.string(),
  unit: z.string(),
  series: z.array(z.string()),
  data: z.array(z.object({x: z.string(), values: z.array(z.number().nullable())})),
});

const Stack = createComponentImplementation(
  {name: 'Stack', schema: z.object({children: CommonSchemas.ChildList})},
  ({props, buildChild}) => (
    <div className="stack">
      {(props.children as string[]).map(id => (
        <Fragment key={id}>{buildChild(id)}</Fragment>
      ))}
    </div>
  ),
);

const Grid = createComponentImplementation(
  {name: 'Grid', schema: z.object({children: CommonSchemas.ChildList})},
  ({props, buildChild}) => (
    <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3">
      {(props.children as string[]).map(id => (
        <Fragment key={id}>{buildChild(id)}</Fragment>
      ))}
    </div>
  ),
);

const Scope = createComponentImplementation(
  {name: 'Scope', schema: z.object({basis: z.array(z.string()), conditions: z.array(z.string())})},
  ({props}) => {
    const lines = [
      {name: '기준', items: props.basis},
      {name: '조건', items: props.conditions},
    ].filter(line => line.items.length > 0);
    if (lines.length === 0) return null;
    return (
      <dl className="scope">
        {lines.map(line => (
          <div key={line.name}>
            <dt>{line.name}</dt>
            <dd>{line.items.join(' · ')}</dd>
          </div>
        ))}
      </dl>
    );
  },
);

const kit = [
  createComponentImplementation(
    {
      name: 'Donut',
      schema: z.object({
        title: z.string(),
        unit: z.string(),
        slices: z.array(z.object({label: z.string(), value: z.number(), rest: z.boolean()})),
        total: z.number(),
      }),
    },
    ({props}) => <Donut {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'LineChart',
      schema: chart.extend({mean}),
    },
    ({props}) => <LineChart {...props} />,
  ),
  createComponentImplementation(
    {name: 'BarChart', schema: chart.extend({subtitle: z.string().optional(), upright: z.boolean().optional(), lead: z.boolean().optional(), mean})},
    ({props}) => <BarChart {...props} />,
  ),
  createComponentImplementation(
    {name: 'PairedBars', schema: series.extend({base: z.number()})},
    ({props}) => <PairedBars {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'PartBars',
      schema: series.extend({
        data: z.array(
          z.object({
            x: z.string(),
            whole: z.number().nullable(),
            part: z.number().nullable(),
            ratio: z.number().nullable(),
          }),
        ),
      }),
    },
    ({props}) => <PartBars {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'Rings',
      schema: z.object({
        title: z.string(),
        subtitle: z.string(),
        unit: z.string(),
        data: z.array(z.object({x: z.string(), ratio: z.number(), parts: z.array(z.number().nullable())})),
      }),
    },
    ({props}) => <Rings {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'Ratings',
      schema: series.extend({full: z.number(), low: z.number(), high: z.number(), base: z.number().nullable(), mean}),
    },
    ({props}) => <Ratings {...props} />,
  ),
  createComponentImplementation({name: 'StackedBars', schema: series}, ({props}) => <StackedBars {...props} />),
  createComponentImplementation(
    {
      name: 'Heatmap',
      schema: z.object({
        title: z.string(),
        subtitle: z.string(),
        label: z.string(),
        unit: z.string(),
        xs: z.array(z.string()),
        ys: z.array(z.string()),
        values: z.array(z.array(z.number().nullable())),
        low: z.number(),
        high: z.number(),
        clipped: z.boolean(),
      }),
    },
    ({props}) => <Heatmap {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'Sparkline',
      schema: z.object({
        label: z.string(),
        unit: z.string(),
        value: z.number(),
        signed: z.boolean(),
        values: z.array(z.number()),
        delta: z.number().nullable(),
        deltaUnit: z.string(),
        against: z.string(),
      }),
    },
    ({props}) => <Sparkline {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'Waterfall',
      schema: z.object({
        title: z.string(),
        unit: z.string(),
        steps: z.array(
          z.object({
            label: z.string(),
            from: z.number(),
            to: z.number(),
            kind: z.enum(['total', 'part', 'up', 'down']),
          }),
        ),
      }),
    },
    ({props}) => <Waterfall {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'StatGroup',
      schema: z.object({
        items: z.array(z.object({label: z.string(), value: cell, unit: z.string(), signed: z.boolean()})),
      }),
    },
    ({props}) => <StatGroup {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'DataTable',
      schema: z.object({
        columns: z.array(
          z.object({
            key: z.string(),
            label: z.string(),
            format: z.enum(['text', 'number', 'badge']),
            tones: z.record(z.enum(['positive', 'negative', 'neutral'])),
          }),
        ),
        rows: z.array(z.record(cell)),
        total: z.record(cell).nullable(),
        title: z.string(),
        whole: z.number().nullable(),
        wholeName: z.string().optional(),
        saveAs: z.string(),
        file: z.object({columns: z.array(z.string()), rows: z.array(z.array(cell))}).nullable(),
      }),
    },
    ({props}) => <DataTable {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'Alert',
      schema: z.object({tone: z.enum(['info', 'warning']), title: z.string(), message: z.string()}),
    },
    ({props}) => <Alert {...props} />,
  ),
  createComponentImplementation(
    {
      name: 'Accordion',
      schema: z.object({items: z.array(z.object({title: z.string(), child: CommonSchemas.ComponentId}))}),
    },
    ({props, buildChild}) => (
      <Accordion items={props.items.map(item => ({title: item.title, child: buildChild(item.child)}))} />
    ),
  ),
  createComponentImplementation(
    {name: 'CodeBlock', schema: z.object({code: z.string(), language: z.string()})},
    ({props}) => <CodeBlock {...props} />,
  ),
];

const Notes = createComponentImplementation(
  {name: 'Notes', schema: z.object({items: z.array(z.string())})},
  ({props}) => (
    <ul className="notes">
      {props.items.map(item => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  ),
);

const Clarify = createComponentImplementation(
  {
    name: 'Clarify',
    schema: z.object({
      terms: z.array(z.object({term: z.string(), question: z.string(), options: z.array(z.string())})),
      answer: CommonSchemas.DynamicString.optional(),
      onAnswer: CommonSchemas.Action,
    }),
  },
  ({props}) => {
    const [picked, setPicked] = useState<Record<string, string>>({});
    const several = props.terms.length > 1;
    const ready = props.terms.every(term => picked[term.term]);
    function pick(term: string, option: string) {
      const next = {...picked, [term]: option};
      setPicked(next);
      props.setAnswer?.(several ? Object.entries(next).map(([name, one]) => `${name}: ${one}`).join(', ') : option);
      if (!several) props.onAnswer?.();
    }
    return (
      <div className="clarify">
        {props.terms.map(term => (
          <fieldset key={term.term}>
            <legend>{term.question}</legend>
            {term.options.map(option => (
              <button key={option} aria-pressed={picked[term.term] === option} onClick={() => pick(term.term, option)}>
                {option}
              </button>
            ))}
          </fieldset>
        ))}
        {several && (
          <button className="confirm" disabled={!ready} onClick={() => props.onAnswer?.()}>
            이대로 조회
          </button>
        )}
      </div>
    );
  },
);

export const catalog = new Catalog(
  ID,
  '1.0',
  [Stack, Grid, Scope, Notes, Clarify, ...kit],
  [],
);
