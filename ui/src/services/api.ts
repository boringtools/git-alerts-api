import apiClient from '@/lib/api-client';
import type {
  LoginCredentials,
  TokenResponse,
  Scan,
  CreateScanRequest,
  Finding,
  FindingSourceRow,
  Asset,
  AssetDomain,
  PaginatedResponse,
  IgnoreFindingType,
  IgnoreFindingDomain,
  CreateIgnoreTypeRequest,
  CreateIgnoreDomainRequest,
  UserIntegration,
  CreateIntegrationRequest,
  SystemSettings,
  UpdateSystemSettingsRequest,
} from '@/types';

// Auth API
export const authApi = {
  login: async (credentials: LoginCredentials): Promise<TokenResponse> => {
    const response = await apiClient.post<TokenResponse>('/api/token/', credentials);
    return response.data;
  },

  refreshToken: async (refresh: string): Promise<{ access: string }> => {
    const response = await apiClient.post<{ access: string }>('/api/token/refresh/', { refresh });
    return response.data;
  },
};

// Scans API
export const scansApi = {
  list: async (params?: {
    type?: string;
    value?: string;
    status?: string;
    created_at?: string;
    completed_at?: string;
    page?: number;
    page_size?: number;
  }): Promise<PaginatedResponse<Scan>> => {
    const queryParams = new URLSearchParams();
    if (params?.type) queryParams.append('type', params.type);
    if (params?.value) queryParams.append('value', params.value);
    if (params?.status) queryParams.append('status', params.status);
    if (params?.created_at) queryParams.append('created_at', params.created_at);
    if (params?.completed_at) queryParams.append('completed_at', params.completed_at);
    if (params?.page) queryParams.append('page', params.page.toString());
    if (params?.page_size) queryParams.append('page_size', params.page_size.toString());

    const response = await apiClient.get<PaginatedResponse<Scan>>(
      `/scans/?${queryParams.toString()}`
    );
    return response.data;
  },

  get: async (id: number): Promise<Scan> => {
    const response = await apiClient.get<Scan>(`/scans/${id}/`);
    return response.data;
  },

  create: async (data: CreateScanRequest): Promise<Scan> => {
    const response = await apiClient.post<Scan>('/scans/', data);
    return response.data;
  },

  delete: async (id: number): Promise<void> => {
    await apiClient.delete(`/scans/${id}/`);
  },

  getFindings: async (scanId: number, page = 1): Promise<PaginatedResponse<Finding>> => {
    const response = await apiClient.get<PaginatedResponse<Finding>>(
      `/scans/${scanId}/findings/?page=${page}`
    );
    return response.data;
  },
};

// Findings API
export const findingsApi = {
  list: async (params?: {
    kind?: string;
    severity?: string;
    type?: string;
    value?: string;
    email?: string;
    repository?: string;
    scan?: number;
    validated?: boolean;
    created_at?: string;
    page?: number;
    page_size?: number;
  }): Promise<PaginatedResponse<Finding>> => {
    const queryParams = new URLSearchParams();
    if (params?.kind) queryParams.append('kind', params.kind);
    if (params?.severity) queryParams.append('severity', params.severity);
    if (params?.type) queryParams.append('type', params.type);
    if (params?.value) queryParams.append('value', params.value);
    if (params?.email) queryParams.append('email', params.email);
    if (params?.repository) queryParams.append('repository', params.repository);
    if (params?.scan) queryParams.append('scan', params.scan.toString());
    if (params?.validated !== undefined) queryParams.append('validated', params.validated.toString());
    if (params?.created_at) queryParams.append('created_at', params.created_at);
    if (params?.page) queryParams.append('page', params.page.toString());
    if (params?.page_size) queryParams.append('page_size', params.page_size.toString());

    const response = await apiClient.get<PaginatedResponse<Finding>>(
      `/findings/?${queryParams.toString()}`
    );
    return response.data;
  },

  listSources: async (params?: {
    search?: string;
    page?: number;
  }): Promise<PaginatedResponse<FindingSourceRow>> => {
    const queryParams = new URLSearchParams();
    if (params?.search) queryParams.append('search', params.search);
    if (params?.page) queryParams.append('page', params.page.toString());

    const response = await apiClient.get<PaginatedResponse<FindingSourceRow>>(
      `/findings/sources/?${queryParams.toString()}`
    );
    return response.data;
  },

  get: async (id: number): Promise<Finding> => {
    const response = await apiClient.get<Finding>(`/findings/${id}/`);
    return response.data;
  },

  update: async (id: number, data: Partial<Finding>): Promise<Finding> => {
    const response = await apiClient.patch<Finding>(`/findings/${id}/`, data);
    return response.data;
  },

  delete: async (id: number): Promise<void> => {
    await apiClient.delete(`/findings/${id}/`);
  },
};

// Assets API
export const assetsApi = {
  list: async (params?: {
    domain?: string;
    state?: string;
    search?: string;
    scan?: number;
    page?: number;
    page_size?: number;
  }): Promise<PaginatedResponse<Asset>> => {
    const queryParams = new URLSearchParams();
    if (params?.domain) queryParams.append('domain', params.domain);
    if (params?.state) queryParams.append('state', params.state);
    if (params?.search) queryParams.append('search', params.search);
    if (params?.scan) queryParams.append('scan', params.scan.toString());
    if (params?.page) queryParams.append('page', params.page.toString());
    if (params?.page_size) queryParams.append('page_size', params.page_size.toString());

    const response = await apiClient.get<PaginatedResponse<Asset>>(
      `/assets/?${queryParams.toString()}`
    );
    return response.data;
  },

  listDomains: async (params?: {
    search?: string;
    page?: number;
  }): Promise<PaginatedResponse<AssetDomain>> => {
    const queryParams = new URLSearchParams();
    if (params?.search) queryParams.append('search', params.search);
    if (params?.page) queryParams.append('page', params.page.toString());

    const response = await apiClient.get<PaginatedResponse<AssetDomain>>(
      `/assets/domains/?${queryParams.toString()}`
    );
    return response.data;
  },

  deleteDomain: async (domain: string): Promise<void> => {
    await apiClient.delete(`/assets/domains/${encodeURIComponent(domain)}/`);
  },
};

// Ignore Rules API
export const ignoreRulesApi = {
  // Finding Types
  listTypes: async (): Promise<IgnoreFindingType[]> => {
    const response = await apiClient.get<IgnoreFindingType[]>('/finding-ignores/types/');
    return response.data;
  },

  createType: async (data: CreateIgnoreTypeRequest): Promise<IgnoreFindingType> => {
    const response = await apiClient.post<IgnoreFindingType>('/finding-ignores/types/', data);
    return response.data;
  },

  deleteType: async (id: number): Promise<void> => {
    await apiClient.delete(`/finding-ignores/types/${id}`);
  },

  // Finding Domains
  listDomains: async (): Promise<IgnoreFindingDomain[]> => {
    const response = await apiClient.get<IgnoreFindingDomain[]>('/finding-ignores/domains/');
    return response.data;
  },

  createDomain: async (data: CreateIgnoreDomainRequest): Promise<IgnoreFindingDomain> => {
    const response = await apiClient.post<IgnoreFindingDomain>('/finding-ignores/domains/', data);
    return response.data;
  },

  deleteDomain: async (id: number): Promise<void> => {
    await apiClient.delete(`/finding-ignores/domains/${id}`);
  },
};

// Integrations API
export const integrationsApi = {
  list: async (): Promise<UserIntegration[]> => {
    const response = await apiClient.get<UserIntegration[]>('/integrations/');
    return response.data;
  },

  create: async (data: CreateIntegrationRequest): Promise<UserIntegration> => {
    const response = await apiClient.post<UserIntegration>('/integrations/', data);
    return response.data;
  },

  validate: async (id: number): Promise<{ message: string; integration_id: number; provider: string; status: string }> => {
    const response = await apiClient.post(`/integrations/${id}/validate/`);
    return response.data;
  },
};

// Settings API
export const settingsApi = {
  get: async (): Promise<SystemSettings> => {
    const response = await apiClient.get<SystemSettings>('/settings/');
    return response.data;
  },

  update: async (data: UpdateSystemSettingsRequest): Promise<SystemSettings> => {
    const response = await apiClient.patch<SystemSettings>('/settings/', data);
    return response.data;
  },
};
