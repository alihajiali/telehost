// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AuthView } from './pages';
import { setCsrf } from './api';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
describe('React sign in',()=>{
 it('uses the cookie session endpoint and includes the bootstrap CSRF token',async()=>{
  const user=userEvent.setup(),onLogin=vi.fn(),fetchMock=vi.fn().mockResolvedValue(new Response(JSON.stringify({id:'1',username:'alice',is_admin:false}),{status:200,headers:{'Content-Type':'application/json'}}));
  vi.stubGlobal('fetch',fetchMock);setCsrf('csrf-fixture');
  render(<MemoryRouter><AuthView theme="light" setTheme={()=>{}} onLogin={onLogin}/></MemoryRouter>);
  await user.type(screen.getByLabelText('نام کاربری'),'alice');
  await user.type(screen.getByLabelText('رمز عبور'),'test-password');
  await user.click(screen.getByRole('button',{name:'ورود'}));
  await waitFor(()=>expect(onLogin).toHaveBeenCalled());
  const [url,options]=fetchMock.mock.calls[0];
  expect(url).toBe('/api/v1/console/session');
  expect(options.headers.get('X-CSRF-Token')).toBe('csrf-fixture');
  expect(options.credentials).toBe('same-origin');
 });
 it('shows a rejected login without pretending the session succeeded',async()=>{
  const user=userEvent.setup(),onLogin=vi.fn();
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:'Invalid username or password'}),{status:401,headers:{'Content-Type':'application/json'}})));
  render(<MemoryRouter><AuthView theme="light" setTheme={()=>{}} onLogin={onLogin}/></MemoryRouter>);
  await user.type(screen.getByLabelText('نام کاربری'),'alice');await user.type(screen.getByLabelText('رمز عبور'),'wrong');await user.click(screen.getByRole('button',{name:'ورود'}));
  await waitFor(()=>expect(screen.getByRole('alert').textContent).toContain('نام کاربری یا رمز عبور درست نیست'));
  expect(onLogin).not.toHaveBeenCalled();
 });
});
