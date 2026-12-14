import axios, { AxiosError, InternalAxiosRequestConfig } from "axios";

const api = axios.create({
  baseURL: "/api",
  headers: { "Content-Type": "application/json" },
});

let refreshPromise: Promise<{ access: string; refresh: string }> | null = null;

export const clearAuthTokens = () => {
  localStorage.removeItem("access");
  localStorage.removeItem("refresh");
};

const refreshAuthTokens = (refresh: string) => {
  if (!refreshPromise) {
    refreshPromise = axios
      .post<{ access: string; refresh: string }>("/api/auth/refresh/", { refresh })
      .then(({ data }) => {
        localStorage.setItem("access", data.access);
        localStorage.setItem("refresh", data.refresh);
        return data;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
};

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (config.data instanceof FormData) {
    delete config.headers["Content-Type"];
  }
  const token = localStorage.getItem("access");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (res) => res,
  async (err: AxiosError) => {
    // err.config can be undefined for errors created before a request is sent
    if (!err.config) return Promise.reject(err);
    const original = err.config as InternalAxiosRequestConfig & { _retry?: boolean };
    if (err.response?.status === 401 && !original._retry) {
      original._retry = true;
      const refresh = localStorage.getItem("refresh");
      if (!refresh) {
        clearAuthTokens();
        window.location.href = "/login";
        return Promise.reject(err);
      }
      try {
        const data = await refreshAuthTokens(refresh);
        original.headers.Authorization = `Bearer ${data.access}`;
        return api(original);
      } catch {
        clearAuthTokens();
        window.location.href = "/login";
        return Promise.reject(err);
      }
    }
    return Promise.reject(err);
  }
);

export default api;
