from utils.api_client import get_client
from utils.pagination import page_params, paged_result


def list_all_scans(page: int = 1, page_size: int = None) -> dict:
    """
    List scans from GitAlerts, newest first, one page at a time

    Args:
        page: Page number to fetch, starting at 1 (default: 1)
        page_size: Results per page, 1 to 100 (default: 25)

    Returns:
        dict: Dictionary containing:
            - scans: list of scans on this page with status, type, findings count, etc.
            - count: total number of matching scans across all pages
            - page: the page number that was returned
            - next_page: the next page number to request, or None on the last page
    """
    params = page_params(page, page_size)

    try:
        client = get_client()
        response = client.request(
            method="GET",
            path="/scans/",
            params=params,
        )
        return paged_result("scans", response, page)
    except Exception as e:
        raise Exception(f"Failed to list scans: {str(e)}")


def fetch_scan_details(id: int) -> dict:
    """
    Fetch a scan from GitAlerts

    Args:
        id : scan id

    Returns:
        dict: return scan details
    """
    try:
        client = get_client()
        response = client.request(method="GET", path=f"/scans/{id}/")
        return response
    except Exception as e:
        raise Exception(f"Failed to fetch scan details for scan ID {id}: {str(e)}")


def create_scan(type: str, value: str) -> dict:
    """
    Create a new scan in GitAlerts

    Args:
        type: The type of scan to create. Valid values:
            - org_repos: GitHub: Organization Repositories
            - org_users: GitHub: Organization Members
            - search_code: GitHub: Code Search
            - search_commits: GitHub: Commit Search
            - search_issues: GitHub: Issue Search
            - search_repos: GitHub: Repository Search
            - search_users: GitHub: User Search
            - js_bundles: Website JavaScript: Single Site (the page and scripts a website serves)
            - js_domain: Website JavaScript: Domain and Sub-domains (the same, for a domain and every sub-domain found)
            - gitlab_group: GitLab: Group (public projects of a group and its subgroups)
            - gitlab_instance: GitLab: Self-Hosted Instance (every public project of a self-hosted GitLab)
            - gitlab_search_projects: GitLab: Project Search (public gitlab.com projects matching a term)
            - postman_search: Postman: Workspace Search (public Postman workspaces matching a term,
              up to 50; needs the Postman integration)
            - postman_workspace: Postman: Workspace (one public Postman workspace; needs the
              Postman integration)
            - domain_hosts: Assets: Host Discovery (list a domain's sub-domains, probe each, save them as assets)
            - domain_exposures: Assets: Exposure Scan (run nuclei over the saved hosts of a domain;
              an active scan that sends many requests to each live host, so only create it
              when the user asks for it on a domain they are allowed to test)
        value: The value/target for the scan (e.g., organization name, search query).
            For js_bundles, a bare hostname such as app.example.com.
            For js_domain, a bare domain such as example.com.
            For domain_hosts, a bare domain such as example.com. The result is read
            with list_assets, it has no findings.
            For domain_exposures, a bare domain that already has assets from a
            domain_hosts scan. Its findings have kind "exposure" and a severity.
            For gitlab_group, a group path on gitlab.com such as my-group/subgroup, or the
            group's https URL on a self-hosted GitLab (https://gitlab.example.com/my-group).
            For gitlab_instance, the bare hostname of a self-hosted GitLab such as
            gitlab.example.com (gitlab.com itself is refused).
            For gitlab_search_projects, a term of 3 to 100 characters matched against project
            names, paths and descriptions on gitlab.com, or topic:<name> to list by topic
            For postman_search, a company or product name of 2 to 100 characters.
            For postman_workspace, a workspace id (UUID) or a link that contains it, such as
            https://go.postman.co/workspace/<id>.

    Returns:
        dict: Created scan details with ID, status, and other information
    """
    valid_types = [
        "org_repos",
        "org_users",
        "search_code",
        "search_commits",
        "search_issues",
        "search_repos",
        "search_users",
        "js_bundles",
        "js_domain",
        "gitlab_group",
        "gitlab_instance",
        "gitlab_search_projects",
        "domain_hosts",
        "domain_exposures",
        "postman_search",
        "postman_workspace",
    ]

    if type not in valid_types:
        raise ValueError(
            f"Invalid scan type '{type}'. Valid types are: {', '.join(valid_types)}"
        )

    try:
        client = get_client()
        response = client.request(
            method="POST", path="/scans/", json={"type": type, "value": value}
        )
        return response
    except Exception as e:
        raise Exception(
            f"Failed to create scan of type '{type}' for value '{value}': {str(e)}"
        )


def delete_scan(id: int) -> dict:
    """
    Delete a scan from GitAlerts

    Args:
        id: The ID of the scan to delete

    Returns:
        dict: Response confirming deletion
    """
    try:
        client = get_client()
        response = client.request(method="DELETE", path=f"/scans/{id}/")
        return {"success": True, "message": f"Scan {id} deleted successfully"}
    except Exception as e:
        raise Exception(f"Failed to delete scan ID {id}: {str(e)}")


def get_scan_findings(id: int, page: int = 1, page_size: int = None) -> dict:
    """
    Get the findings for a specific scan, one page at a time

    Args:
        id: The ID of the scan to get findings for
        page: Page number to fetch, starting at 1 (default: 1)
        page_size: Results per page, 1 to 100 (default: 25)

    Returns:
        dict: Dictionary containing:
            - findings: list of findings on this page, including description, repository info, etc.
            - count: total number of matching findings across all pages
            - page: the page number that was returned
            - next_page: the next page number to request, or None on the last page
    """
    params = page_params(page, page_size)

    try:
        client = get_client()
        response = client.request(
            method="GET", path=f"/scans/{id}/findings/", params=params
        )
        return paged_result("findings", response, page)
    except Exception as e:
        raise Exception(f"Failed to get findings for scan ID {id}: {str(e)}")
