import React, { createContext, useContext, useState } from 'react';
import type { ReactNode } from 'react';
import { authApi } from '@/services/api';
import type { LoginCredentials, TokenResponse, User } from '@/types';

interface AuthContextType {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (credentials: LoginCredentials) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

// eslint-disable-next-line react-refresh/only-export-components -- the hook lives beside its provider
export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

// Check if user is already logged in
const readStoredUser = (): User | null => {
  const token = localStorage.getItem('access_token');
  const storedUser = localStorage.getItem('user');

  if (token && storedUser) {
    try {
      return JSON.parse(storedUser);
    } catch (error) {
      console.error('Failed to parse stored user data:', error);
      // Clear invalid data
      localStorage.removeItem('access_token');
      localStorage.removeItem('refresh_token');
      localStorage.removeItem('user');
    }
  }
  return null;
};

interface AuthProviderProps {
  children: ReactNode;
}

export const AuthProvider: React.FC<AuthProviderProps> = ({ children }) => {
  // The stored session is read during the first render, so there is no loading phase.
  const [user, setUser] = useState<User | null>(readStoredUser);
  const isLoading = false;

  const login = async (credentials: LoginCredentials) => {
    try {
      const tokens: TokenResponse = await authApi.login(credentials);
      localStorage.setItem('access_token', tokens.access);
      localStorage.setItem('refresh_token', tokens.refresh);

      // Decode user data from JWT payload
      const payload = JSON.parse(atob(tokens.access.split('.')[1]));
      const userData: User = { id: payload.user_id, username: credentials.username, email: '' };
      localStorage.setItem('user', JSON.stringify(userData));
      setUser(userData);
    } catch (error) {
      console.error('Login failed:', error);
      throw error;
    }
  };

  const logout = () => {
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user');
    setUser(null);
  };

  const value: AuthContextType = {
    user,
    isAuthenticated: !!user,
    isLoading,
    login,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};
