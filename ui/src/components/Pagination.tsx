import React from 'react';
import { PAGE_SIZE, pageRange } from '@/lib/pagination';

interface PaginationProps {
  /** Current page, starting at 1. */
  page: number;
  /** Total number of rows across all pages, as reported by the API. */
  count: number;
  onPageChange: (page: number) => void;
  pageSize?: number;
}

/** Previous / Next controls for a paginated list. Renders nothing when everything fits on one page. */
export const Pagination: React.FC<PaginationProps> = ({
  page,
  count,
  onPageChange,
  pageSize = PAGE_SIZE,
}) => {
  const { from, to, totalPages } = pageRange(page, pageSize, count);

  if (totalPages <= 1) {
    return null;
  }

  const buttonClass =
    'px-3 py-1.5 text-sm font-medium rounded-md border border-border text-foreground ' +
    'hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed';

  return (
    <nav className="flex items-center justify-between" aria-label="Pagination">
      <p className="text-sm text-muted-foreground">
        Showing {from}-{to} of {count}
      </p>
      <div className="flex items-center space-x-3">
        <button
          type="button"
          className={buttonClass}
          onClick={() => onPageChange(page - 1)}
          disabled={page <= 1}
        >
          Previous
        </button>
        <span className="text-sm text-muted-foreground">
          Page {page} of {totalPages}
        </span>
        <button
          type="button"
          className={buttonClass}
          onClick={() => onPageChange(page + 1)}
          disabled={page >= totalPages}
        >
          Next
        </button>
      </div>
    </nav>
  );
};
