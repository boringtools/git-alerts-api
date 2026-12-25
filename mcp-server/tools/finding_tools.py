from utils.api_client import get_client
from utils.pagination import page_params, paged_result


def list_all_findings(
    type: str = None,
    repository: str = None,
    email: str = None,
    validated: bool = None,
    scan_id: int = None,
    search: str = None,
    page: int = 1,
    page_size: int = None,
    kind: str = None,
    severity: str = None
) -> dict:
    """
    List findings from GitAlerts with optional filtering, one page at a time

    Args:
        type: Filter by finding type (e.g., "AWS Access Key", "API Key")
        repository: Filter by repository name
        email: Filter by committer email
        validated: Filter by validation status (True/False)
        scan_id: Filter by scan ID
        search: Search in repository, email, description, value, or commit_hash
        page: Page number to fetch, starting at 1 (default: 1)
        page_size: Results per page, 1 to 100 (default: 25)
        kind: Filter by kind of finding: "secret" (a leaked credential) or
            "exposure" (something a host exposes, such as an open panel)
        severity: Filter by severity: "info", "low", "medium", "high" or "critical".
            Only exposures are rated; a secret has an empty severity

    Returns:
        dict: Dictionary containing:
            - findings: list of findings on this page with type, value, repository, file, line, commit info, etc.
            - count: total number of matching findings across all pages
            - page: the page number that was returned
            - next_page: the next page number to request, or None on the last page
    """
    params = page_params(page, page_size)

    try:
        client = get_client()

        if type:
            params["type"] = type
        if repository:
            params["repository"] = repository
        if email:
            params["email"] = email
        if validated is not None:
            params["validated"] = validated
        if scan_id:
            params["scan"] = scan_id
        if search:
            params["search"] = search
        if kind:
            params["kind"] = kind
        if severity:
            params["severity"] = severity

        response = client.request(
            method="GET",
            path="/findings/",
            params=params
        )
        return paged_result("findings", response, page)
    except Exception as e:
        raise Exception(f"Failed to list findings: {str(e)}")


def list_finding_sources(
    search: str = None,
    page: int = 1,
    page_size: int = None
) -> dict:
    """
    List where findings were found, with the number of findings in each place, one page at a time

    A source is a repository, a GitLab project, a website, a Postman workspace
    or a host. Use this first for an overview, then list_all_findings with
    `repository` set to a source to read its findings.

    Args:
        search: Search in the source (repository, site, workspace or host)
        page: Page number to fetch, starting at 1 (default: 1)
        page_size: Results per page, 1 to 100 (default: 25)

    Returns:
        dict: Dictionary containing:
            - sources: list of sources on this page, each with repository, scan_type,
              total, unvalidated, secrets and exposures counts and last_found
            - count: total number of matching sources across all pages
            - page: the page number that was returned
            - next_page: the next page number to request, or None on the last page
    """
    params = page_params(page, page_size)

    try:
        client = get_client()

        if search:
            params["search"] = search

        response = client.request(
            method="GET",
            path="/findings/sources/",
            params=params
        )
        return paged_result("sources", response, page)
    except Exception as e:
        raise Exception(f"Failed to list finding sources: {str(e)}")


def get_finding_details(id: int) -> dict:
    """
    Get detailed information about a specific finding

    Args:
        id: The ID of the finding to retrieve

    Returns:
        dict: Detailed finding information including repository, file, line, commit, and secret value
    """
    try:
        client = get_client()
        response = client.request(method="GET", path=f"/findings/{id}/")
        return response
    except Exception as e:
        raise Exception(f"Failed to get finding details for ID {id}: {str(e)}")


def update_finding(id: int, validated: bool) -> dict:
    """
    Update a finding (primarily to mark as validated or not)

    Args:
        id: The ID of the finding to update
        validated: Whether the finding has been validated as a true positive

    Returns:
        dict: Updated finding details
    """
    try:
        client = get_client()
        response = client.request(
            method="PATCH",
            path=f"/findings/{id}/",
            json={"validated": validated}
        )
        return response
    except Exception as e:
        raise Exception(f"Failed to update finding ID {id}: {str(e)}")


def delete_finding(id: int) -> dict:
    """
    Delete a finding from GitAlerts

    Args:
        id: The ID of the finding to delete

    Returns:
        dict: Response confirming deletion
    """
    try:
        client = get_client()
        response = client.request(method="DELETE", path=f"/findings/{id}/")
        return {"success": True, "message": f"Finding {id} deleted successfully"}
    except Exception as e:
        raise Exception(f"Failed to delete finding ID {id}: {str(e)}")


def list_ignore_types() -> dict:
    """
    List all ignored finding types

    Returns:
        dict: Dictionary containing 'ignore_types' key with list of finding types that are being ignored in scans
    """
    try:
        client = get_client()
        response = client.request(method="GET", path="/finding-ignores/types/")
        return {"ignore_types": response}
    except Exception as e:
        raise Exception(f"Failed to list ignored finding types: {str(e)}")


def create_ignore_type(type: str) -> dict:
    """
    Add a finding type to the ignore list (e.g., to filter out false positives)

    Args:
        type: The finding type to ignore (e.g., "Generic API Key", "test_credential")

    Returns:
        dict: Created ignore type entry with ID
    """
    try:
        client = get_client()
        response = client.request(
            method="POST",
            path="/finding-ignores/types/",
            json={"type": type}
        )
        return response
    except Exception as e:
        raise Exception(f"Failed to create ignore type '{type}': {str(e)}")


def delete_ignore_type(id: int) -> dict:
    """
    Remove a finding type from the ignore list

    Args:
        id: The ID of the ignore type entry to delete

    Returns:
        dict: Response confirming deletion
    """
    try:
        client = get_client()
        response = client.request(method="DELETE", path=f"/finding-ignores/types/{id}")
        return {"success": True, "message": f"Ignore type {id} deleted successfully"}
    except Exception as e:
        raise Exception(f"Failed to delete ignore type ID {id}: {str(e)}")


def list_ignore_domains() -> dict:
    """
    List all ignored email domains

    Returns:
        dict: Dictionary containing 'ignore_domains' key with list of email domains that are being ignored in findings
    """
    try:
        client = get_client()
        response = client.request(method="GET", path="/finding-ignores/domains/")
        return {"ignore_domains": response}
    except Exception as e:
        raise Exception(f"Failed to list ignored domains: {str(e)}")


def create_ignore_domain(domain: str) -> dict:
    """
    Add an email domain to the ignore list (e.g., to filter out internal test accounts)

    Args:
        domain: The email domain to ignore (e.g., "example.com", "test.internal")

    Returns:
        dict: Created ignore domain entry with ID
    """
    try:
        client = get_client()
        response = client.request(
            method="POST",
            path="/finding-ignores/domains/",
            json={"domain": domain}
        )
        return response
    except Exception as e:
        raise Exception(f"Failed to create ignore domain '{domain}': {str(e)}")


def delete_ignore_domain(id: int) -> dict:
    """
    Remove an email domain from the ignore list

    Args:
        id: The ID of the ignore domain entry to delete

    Returns:
        dict: Response confirming deletion
    """
    try:
        client = get_client()
        response = client.request(method="DELETE", path=f"/finding-ignores/domains/{id}")
        return {"success": True, "message": f"Ignore domain {id} deleted successfully"}
    except Exception as e:
        raise Exception(f"Failed to delete ignore domain ID {id}: {str(e)}")
