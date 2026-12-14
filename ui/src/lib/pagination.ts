/** Must match `StandardPagination.page_size` in the API (api/core/pagination.py). */
export const PAGE_SIZE = 25;

/** Current page from the URL. Anything that is not a positive whole number means page 1. */
export const pageFromParams = (params: URLSearchParams): number => {
  const page = Number(params.get('page'));
  return Number.isInteger(page) && page >= 1 ? page : 1;
};

/** URL parameters for another page. Page 1 is the default, so it is left out of the URL. */
export const withPage = (params: URLSearchParams, page: number): URLSearchParams => {
  const next = new URLSearchParams(params);
  if (page > 1) {
    next.set('page', String(page));
  } else {
    next.delete('page');
  }
  return next;
};

export interface PageRange {
  /** 1-based position of the first row on the page, 0 when there are no rows. */
  from: number;
  to: number;
  totalPages: number;
}

export const pageRange = (page: number, pageSize: number, count: number): PageRange => {
  if (count <= 0) {
    return { from: 0, to: 0, totalPages: 1 };
  }
  return {
    from: (page - 1) * pageSize + 1,
    to: Math.min(page * pageSize, count),
    totalPages: Math.ceil(count / pageSize),
  };
};
