"use client";

import { useMemo } from "react";
import {
  createFilteredRowModel,
  createPaginatedRowModel,
  createSortedRowModel,
  columnFilteringFeature,
  filterFn_includesString,
  globalFilteringFeature,
  rowPaginationFeature,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
} from "@tanstack/react-table";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown, Download, Search } from "lucide-react";
import { resultOf, toCsv } from "./csv";
import { download } from "./download";
import { formatNumber, hasFraction } from "./format";
import { Button } from "./ui/button";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "./ui/table";
import { cn } from "./utils";

type Tone = "positive" | "negative" | "neutral";
type Row = Record<string, unknown>;
type Col = { key: string; label: string; format: "text" | "number" | "badge"; tones: Record<string, Tone> };
type Total = Record<string, unknown> | null;

const tableFeats = tableFeatures({
  rowSortingFeature,
  rowPaginationFeature,
  columnFilteringFeature,
  globalFilteringFeature,
  sortedRowModel: createSortedRowModel(),
  paginatedRowModel: createPaginatedRowModel(),
  filteredRowModel: createFilteredRowModel(),
  filterFns: { includesString: filterFn_includesString },
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
});

const PAGE = 10;

/** Keeps the row names in sight while a wide table scrolls sideways. */
const STUCK = "sticky left-0 z-10 bg-(--a2-surface)";

const TONE: Record<Tone, string> = {
  positive:
    "bg-[color-mix(in_oklch,var(--a2-positive)_13%,transparent)] text-(--a2-positive) border-[color-mix(in_oklch,var(--a2-positive)_24%,transparent)]",
  negative:
    "bg-[color-mix(in_oklch,var(--a2-negative)_13%,transparent)] text-(--a2-negative) border-[color-mix(in_oklch,var(--a2-negative)_24%,transparent)]",
  neutral: "bg-black/5 dark:bg-white/8 text-muted-foreground border-(--a2-line)",
};

function Badge({ tone, children }: { tone: Tone; children: string }) {
  return (
    <span className={cn("inline-flex h-6 items-center rounded-full border px-2.5 text-[12.5px] font-medium", TONE[tone])}>
      {children}
    </span>
  );
}

type Props = {
  columns: Col[];
  rows: Row[];
  total: Total;
  title: string;
  /** The value over the whole result, for a table whose cells do not sit under one metric column. */
  whole: number | null;
  wholeName?: string;
  saveAs: string;
  /** The query result, when this table shows it in another shape. */
  file: { columns: string[]; rows: unknown[][] } | null;
};

export function DataTable({ columns, rows, total, title, whole, wholeName = "합계", saveAs, file }: Props) {
  const fixed = useMemo(
    () => new Set(columns.filter((c) => hasFraction(rows.map((r) => r[c.key]))).map((c) => c.key)),
    [columns, rows],
  );
  const cols = useMemo<ColumnDef<typeof tableFeats, Row>[]>(
    () =>
      columns.map((c) => ({
        id: c.key,
        accessorFn: (row: Row) => (row[c.key] ?? undefined) as never,
        header: c.label,
        cell: (ctx) => {
          const shown = formatNumber(ctx.row.original[c.key], { fixed: fixed.has(c.key) });
          const tone = c.format === "badge" ? c.tones[shown] : undefined;
          return tone ? <Badge tone={tone}>{shown}</Badge> : shown;
        },
        sortFn: c.format === "number" ? "basic" : "alphanumeric",
        sortUndefined: "last",
      })),
    [columns, fixed],
  );

  const table = useTable({
    features: tableFeats,
    columns: cols,
    data: rows,
    globalFilterFn: "includesString",
    getColumnCanGlobalFilter: () => true,
    initialState: { pagination: { pageIndex: 0, pageSize: PAGE }, sorting: [], globalFilter: "" },
  });

  const { pageIndex, pageSize: size } = table.state.pagination;
  const pageCount = Math.max(1, table.getPageCount());
  const searched = String(table.state.globalFilter ?? "");
  const filtered = table.getFilteredRowModel().rows.length;
  const from = filtered === 0 ? 0 : pageIndex * size + 1;
  const to = Math.min(filtered, (pageIndex + 1) * size);
  const showPager = rows.length > size;
  const save = () =>
    download(saveAs, "csv", toCsv(file ? [file.columns, ...file.rows] : resultOf(columns, rows, total)));

  return (
    <div className="a2-card isolate flex w-full min-w-0 flex-col overflow-hidden">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5">
          {title ? <h3 className="text-[13px] font-semibold">{title}</h3> : null}
          {whole !== null ? <span className="text-[13px] text-muted-foreground">{wholeName} {formatNumber(whole)}</span> : null}
          {showPager ? (
        <label className="relative ml-auto w-56 max-w-full">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={searched}
            onChange={(e) => table.setGlobalFilter(e.target.value)}
            placeholder="행 검색"
            aria-label="표에서 행 검색"
            className="h-8 w-full rounded-lg border border-(--a2-line) bg-transparent pr-2 pl-8 text-[13px] outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
          />
        </label>
          ) : null}
          <Button variant="ghost" size="sm" className={cn("-mr-2", !showPager && "ml-auto")} onClick={save}>
            <Download />
            CSV
          </Button>
        </div>
      <div className="min-w-0">
        <Table className="text-[14px]">
          <TableHeader>
            {table.getHeaderGroups().map((group) => (
              <TableRow key={group.id} className="border-(--a2-line) hover:bg-transparent">
                {group.headers.map((header) => {
                  const col = columns.find((c) => c.key === header.column.id);
                  const right = col?.format === "number";
                  const sorted = header.column.getIsSorted();
                  const SortIcon =
                    sorted === "asc" ? ArrowUp : sorted === "desc" ? ArrowDown : ChevronsUpDown;
                  return (
                    <TableHead
                      key={header.id}
                      className={cn(
                        "h-9 px-4 text-[12.5px] font-medium text-muted-foreground",
                        right && "text-right whitespace-normal break-keep",
                        col === columns[0] && STUCK,
                      )}
                    >
                      <button
                        type="button"
                        onClick={header.column.getToggleSortingHandler()}
                        className={cn(
                          "group/sort flex w-full items-center gap-1 rounded-sm outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50",
                          right && "min-w-20 flex-row-reverse text-right",
                          sorted && "text-foreground",
                        )}
                      >
                        <table.FlexRender header={header} />
                        <SortIcon
                          className={cn(
                            "size-3 shrink-0 transition-opacity",
                            sorted ? "opacity-90" : "opacity-0 group-hover/sort:opacity-50",
                          )}
                        />
                      </button>
                    </TableHead>
                  );
                })}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.map((row) => (
              <TableRow
                key={row.id}
                className="group/row border-(--a2-line) hover:bg-[color-mix(in_srgb,var(--a2-surface),var(--foreground)_3%)]"
              >
                {row.getAllCells().map((cell) => {
                  const col = columns.find((c) => c.key === cell.column.id);
                  const right = col?.format === "number";
                  return (
                    <TableCell
                      key={cell.id}
                      className={cn(
                        "h-10 px-4 py-2 tabular-nums",
                        right ? "text-right" : "text-foreground/90",
                        col === columns[0] && cn("font-medium text-foreground", STUCK, "group-hover/row:bg-[color-mix(in_srgb,var(--a2-surface),var(--foreground)_3%)]"),
                      )}
                    >
                      <table.FlexRender cell={cell} />
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
            {filtered === 0 ? (
              <TableRow className="hover:bg-transparent">
                <TableCell colSpan={columns.length} className="h-16 text-center text-muted-foreground">
                  찾는 행이 없습니다
                </TableCell>
              </TableRow>
            ) : null}
          </TableBody>
          {total && !searched ? (
            <TableFooter className="border-(--a2-line) bg-transparent">
              <TableRow className="hover:bg-transparent">
                {columns.map((c) => (
                  <TableCell
                    key={c.key}
                    className={cn("h-10 px-4 py-2 tabular-nums", c.format === "number" && "text-right")}
                  >
                    {total[c.key] == null && c.format !== "number"
                      ? ""
                      : formatNumber(total[c.key], { fixed: fixed.has(c.key) })}
                  </TableCell>
                ))}
              </TableRow>
            </TableFooter>
          ) : null}
        </Table>
      </div>
      {showPager ? (
        <div className="flex items-center justify-between gap-3 border-t border-(--a2-line) px-4 py-2">
          <span className="text-[12.5px] text-muted-foreground tabular-nums">
            {filtered.toLocaleString("ko-KR")}행 중 {from}~{to}행
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon-xs"
              aria-label="이전 쪽"
              disabled={!table.getCanPreviousPage()}
              onClick={() => table.previousPage()}
            >
              <ChevronLeft />
            </Button>
            <span className="min-w-12 text-center text-[12.5px] text-muted-foreground tabular-nums">
              {pageIndex + 1} / {pageCount}
            </span>
            <Button
              variant="ghost"
              size="icon-xs"
              aria-label="다음 쪽"
              disabled={!table.getCanNextPage()}
              onClick={() => table.nextPage()}
            >
              <ChevronRight />
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
