"use client";

import { useMemo } from "react";
import {
  createPaginatedRowModel,
  createSortedRowModel,
  rowPaginationFeature,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  tableFeatures,
  useTable,
} from "@tanstack/react-table";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown } from "lucide-react";
import { formatNumber, hasFraction } from "./format";
import { Button } from "./ui/button";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "./ui/table";
import { cn } from "./utils";

type Row = Record<string, unknown>;
type Col = { key: string; label: string; format: "text" | "number" };
type Total = Record<string, unknown> | null;

const tableFeats = tableFeatures({
  rowSortingFeature,
  rowPaginationFeature,
  sortedRowModel: createSortedRowModel(),
  paginatedRowModel: createPaginatedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
});

const PAGE = 10;

export function DataTable({ columns, rows, total }: { columns: Col[]; rows: Row[]; total: Total }) {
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
        cell: (ctx) => formatNumber(ctx.row.original[c.key], { fixed: fixed.has(c.key) }),
        sortFn: c.format === "number" ? "basic" : "alphanumeric",
        sortUndefined: "last",
      })),
    [columns, fixed],
  );

  const table = useTable({
    features: tableFeats,
    columns: cols,
    data: rows,
    initialState: { pagination: { pageIndex: 0, pageSize: PAGE }, sorting: [] },
  });

  const { pageIndex, pageSize: size } = table.state.pagination;
  const pageCount = Math.max(1, table.getPageCount());
  const from = pageIndex * size + 1;
  const to = Math.min(rows.length, (pageIndex + 1) * size);
  const showPager = rows.length > size;

  return (
    <div className="a2-card flex w-full min-w-0 flex-col overflow-hidden">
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
                        "h-9 bg-black/[0.015] dark:bg-white/[0.015] px-4 text-[12.5px] font-medium text-muted-foreground",
                        right && "text-right",
                      )}
                    >
                      <button
                        type="button"
                        onClick={header.column.getToggleSortingHandler()}
                        className={cn(
                          "group/sort flex w-full items-center gap-1 rounded-sm outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50",
                          right && "flex-row-reverse",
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
                className="border-(--a2-line) hover:bg-black/[0.025] dark:hover:bg-white/[0.025]"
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
                        col === columns[0] && "font-medium text-foreground",
                      )}
                    >
                      <table.FlexRender cell={cell} />
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
          {total ? (
            <TableFooter className="border-(--a2-line) bg-transparent">
              <TableRow className="hover:bg-transparent">
                {columns.map((c, i) => (
                  <TableCell
                    key={c.key}
                    className={cn("h-10 px-4 py-2 tabular-nums", c.format === "number" && "text-right")}
                  >
                    {total[c.key] == null && c.format === "text"
                      ? i === 0
                        ? "합계"
                        : ""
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
            {rows.length.toLocaleString("ko-KR")}행 중 {from}~{to}행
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
