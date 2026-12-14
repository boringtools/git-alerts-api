from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """Page-number pagination for the lists that grow without limit

    Response shape: {"count": int, "next": url|null, "previous": url|null,
    "results": [...]}. Clients pick a page with ?page= and may ask for a
    smaller or larger page with ?page_size=, up to max_page_size.
    """

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
