import { describe, expect, it } from 'vitest';
import { PAGE_SIZE, pageFromParams, pageRange, withPage } from '@/lib/pagination';

describe('PAGE_SIZE', () => {
  it('matches the API page size', () => {
    // api/core/pagination.py: StandardPagination.page_size
    expect(PAGE_SIZE).toBe(25);
  });
});

describe('pageFromParams', () => {
  it.each([
    ['', 1],
    ['page=1', 1],
    ['page=4', 4],
    ['page=0', 1],
    ['page=-2', 1],
    ['page=2.5', 1],
    ['page=abc', 1],
    ['status=completed', 1],
  ])('reads "%s" as page %i', (query, expected) => {
    expect(pageFromParams(new URLSearchParams(query))).toBe(expected);
  });
});

describe('withPage', () => {
  it('sets the page and keeps the filters', () => {
    const next = withPage(new URLSearchParams('status=completed'), 3);

    expect(next.toString()).toBe('status=completed&page=3');
  });

  it('drops the parameter for page 1', () => {
    const next = withPage(new URLSearchParams('status=completed&page=3'), 1);

    expect(next.toString()).toBe('status=completed');
  });

  it('does not change the parameters it was given', () => {
    const original = new URLSearchParams('page=2');

    withPage(original, 5);

    expect(original.toString()).toBe('page=2');
  });
});

describe('pageRange', () => {
  it.each([
    [1, 25, 137, { from: 1, to: 25, totalPages: 6 }],
    [2, 25, 137, { from: 26, to: 50, totalPages: 6 }],
    [6, 25, 137, { from: 126, to: 137, totalPages: 6 }],
    [1, 25, 25, { from: 1, to: 25, totalPages: 1 }],
    [1, 25, 26, { from: 1, to: 25, totalPages: 2 }],
    [1, 25, 3, { from: 1, to: 3, totalPages: 1 }],
    [1, 25, 0, { from: 0, to: 0, totalPages: 1 }],
  ])('page %i of size %i over %i rows', (page, pageSize, count, expected) => {
    expect(pageRange(page, pageSize, count)).toEqual(expected);
  });
});
