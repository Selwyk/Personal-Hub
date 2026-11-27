import { test, expect } from '@playwright/test';
import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { createHmac } from 'node:crypto';
import AxeBuilder from '@axe-core/playwright';

test.skip(process.env.HUB_DOCKGE_E2E !== '1', 'Requires a fresh local synthetic Dockge package');

function totp(secret: string) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'; let bits = '';
  for (const char of secret) bits += alphabet.indexOf(char).toString(2).padStart(5, '0');
  const key = Buffer.from((bits.match(/.{8}/g) || []).map(part => parseInt(part, 2)));
  const counter = Buffer.alloc(8); counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const digest = createHmac('sha1', key).update(counter).digest(); const offset = digest[19] & 15;
  return ((digest.readUInt32BE(offset) & 0x7fffffff) % 1000000).toString().padStart(6, '0');
}

test('Dockge: propietario real de CLI, alta TOTP, Tareas y sesión segura', async ({ page, context }) => {
  const profilePath = process.env.HUB_DOCKGE_PROFILE!;
  const profile = JSON.parse(await readFile(profilePath, 'utf8'));
  expect(profile.synthetic).toBe(true);
  expect(profile.domain).toBe('personal');
  expect(new URL(profile.origin).hostname).toBe('localhost');
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', r => { if (r.status() >= 500) errors.push('HTTP ' + r.status()); });
  await page.goto(profile.origin);
  await page.getByLabel('Usuario', { exact: true }).fill('synthetic-owner');
  await page.getByLabel('Contraseña', { exact: true }).fill('Synthetic Dockge owner password 2026!');
  await page.getByRole('button', { name: 'Entrar', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Protege tu cuenta' })).toBeVisible();
  expect((await page.request.get(profile.origin + '/api/v1/tasks')).status()).toBe(403);
  await page.getByRole('button', { name: 'Configurar aplicación autenticadora' }).click();
  const secret = await page.locator('.manual-key').innerText();
  await page.getByLabel('Código de confirmación', { exact: true }).fill(totp(secret));
  await page.getByRole('button', { name: 'Confirmar y activar' }).click();
  await expect(page.getByRole('heading', { name: 'Guarda tus códigos de recuperación' })).toBeVisible();
  expect(await page.locator('.recovery-codes code').count()).toBe(10);
  await page.getByRole('button', { name: 'He guardado los códigos' }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Tareas', exact: true }).click();
  await page.getByRole('button', { name: 'Nueva tarea', exact: true }).click();
  await page.getByLabel('Título', { exact: true }).fill('Synthetic Dockge task');
  await page.getByRole('button', { name: 'Guardar tarea' }).click();
  await page.getByRole('button', { name: 'Editar Synthetic Dockge task' }).click();
  await page.getByLabel('Título', { exact: true }).fill('Synthetic Dockge task updated');
  await page.getByRole('combobox', { name: 'Prioridad', exact: true }).selectOption('high');
  await page.getByLabel('Vencimiento opcional').fill('2026-12-31');
  await page.getByRole('button', { name: 'Guardar tarea' }).click();
  await page.getByRole('button', { name: 'Completar Synthetic Dockge task updated' }).click();
  await expect(page.getByRole('region', { name: 'Lista de tareas' }).getByText('Completada', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Editar Synthetic Dockge task updated' }).click();
  await page.getByRole('combobox', { name: 'Estado', exact: true }).selectOption('todo');
  await page.getByRole('button', { name: 'Guardar tarea' }).click();
  await page.reload();
  const exported = await (await page.request.get(profile.origin + '/api/v1/tasks/export')).json();
  expect(exported.tasks).toHaveLength(1);
  expect(exported.tasks[0]).toMatchObject({ priority: 'high', due_on: '2026-12-31', completed_at: null });
  const session = (await context.cookies()).find(c => c.name.endsWith('_session'))!;
  expect(session.secure).toBe(true); expect(session.httpOnly).toBe(true);
  expect(session.name).toMatch(/^__Host-hub_/); expect(session.sameSite).toBe('Strict');
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  // Fixture material only; never published or included in the installation bundle.
  await writeFile(path.join(path.dirname(profilePath), 'synthetic-totp.txt'), secret);
  await context.storageState({ path: path.join(path.dirname(profilePath), 'browser-state.json') });
  expect(errors).toEqual([]);
});
