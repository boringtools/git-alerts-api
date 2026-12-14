"""Helpers for the GitAlerts API endpoints that return one page at a time."""

MAX_PAGE_SIZE = 100


def page_params(page: int, page_size: int = None) -> dict:
    """Validate the paging arguments and turn them into query parameters"""
    if page < 1:
        raise ValueError("page must be 1 or greater")

    params = {"page": page}

    if page_size is not None:
        if page_size < 1 or page_size > MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")
        params["page_size"] = page_size

    return params


def paged_result(key: str, response: dict, page: int) -> dict:
    """Shape one page of an API list response for an MCP client

    `next_page` tells the caller whether to ask again: it is the next page
    number, or None on the last page.
    """
    return {
        key: response["results"],
        "count": response["count"],
        "page": page,
        "next_page": page + 1 if response.get("next") else None,
    }
