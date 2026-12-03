import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 60000,
});

// Function to attach Clerk JWT token getter dynamically
let tokenGetter: (() => Promise<string | null>) | null = null;

export const setAuthTokenGetter = (getter: () => Promise<string | null>) => {
  tokenGetter = getter;
};

apiClient.interceptors.request.use(async (config) => {
  if (tokenGetter) {
    try {
      const token = await tokenGetter();
      if (token) {
        config.headers.Authorization = `Bearer ${token}`;
      } else {
        config.headers['X-Demo-User'] = 'user_enterprise_demo';
      }
    } catch {
      config.headers['X-Demo-User'] = 'user_enterprise_demo';
    }
  } else {
    config.headers['X-Demo-User'] = 'user_enterprise_demo';
  }
  return config;
});

export function extractApiError(error: any, fallback = 'An unexpected error occurred'): string {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item: any) => {
        if (typeof item === 'string') return item;
        const field = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : '';
        const msg = item?.msg || JSON.stringify(item);
        return field ? `${field}: ${msg}` : msg;
      })
      .join('; ');
  }
  if (typeof error?.message === 'string' && error.message.trim()) {
    return error.message;
  }
  return fallback;
}

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const message = extractApiError(error);
    console.error('API Error:', message);
    return Promise.reject(error);
  }
);
