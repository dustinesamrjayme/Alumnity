import { describe, it, expect, beforeEach } from 'vitest';
import { StorageService } from '../../src/app/core/storage.service';

// Minimal in-memory IndexedDB shim implementing the subset used by StorageService
function createInMemoryIndexedDB() {
  const databases = new Map<string, Map<string, Map<IDBValidKey, unknown>>>();

  function makeRequest<T>(executor: () => T): IDBRequest<T> {
    const req: any = { result: undefined, error: null, onsuccess: null, onerror: null };
    queueMicrotask(() => {
      try {
        req.result = executor();
        req.onsuccess?.({ target: req });
      } catch (err) {
        req.error = err;
        req.onerror?.({ target: req });
      }
    });
    return req as IDBRequest<T>;
  }

  return {
    open(name: string) {
      const req: any = { result: undefined, error: null, onupgradeneeded: null, onsuccess: null, onerror: null };
      queueMicrotask(() => {
        const isNew = !databases.has(name);
        if (isNew) databases.set(name, new Map());
        const stores = databases.get(name)!;
        const db: any = {
          createObjectStore(storeName: string) {
            if (!stores.has(storeName)) stores.set(storeName, new Map());
            return {};
          },
          transaction(storeName: string) {
            const storeMap = stores.get(storeName)!;
            return {
              onabort: null,
              objectStore() {
                return {
                  get: (key: IDBValidKey) => makeRequest(() => storeMap.get(key)),
                  put: (value: unknown, key: IDBValidKey) =>
                    makeRequest(() => {
                      if (typeof value === 'function') {
                        throw new DOMException('Functions cannot be cloned into IndexedDB', 'DataCloneError');
                      }
                      storeMap.set(key, structuredClone(value));
                      return key;
                    }),
                  delete: (key: IDBValidKey) => makeRequest(() => { storeMap.delete(key); return undefined; }),
                  clear: () => makeRequest(() => { storeMap.clear(); return undefined; }),
                };
              },
            };
          },
          close() {},
        };
        req.result = db;
        if (isNew) req.onupgradeneeded?.({ target: req });
        req.onsuccess?.({ target: req });
      });
      return req;
    },
  };
}

describe('StorageService (IndexedDB NoSQL evidence TC-NOSQL-01 to TC-NOSQL-03)', () => {
  let service: StorageService;

  beforeEach(() => {
    (globalThis as any).indexedDB = createInMemoryIndexedDB();
    service = new StorageService();
  });

  it('TC-NOSQL-01: queues one offline check-in under plv.checkin.queue.v1 and reads it back', async () => {
    const item = [{
      client_id: '11111111-1111-4111-8111-111111111111',
      registration_id: 42,
      device_time: '2026-12-06T10:00:00Z',
      device_id: 'phone-A',
      is_offline: true,
    }];
    await service.set('plv.checkin.queue.v1', item);
    const read = await service.get<typeof item>('plv.checkin.queue.v1');
    expect(read).toEqual(item);
  });

  it('TC-NOSQL-02: reads cached attendee list for event 57 and returns null for a missing key', async () => {
    const cache = {
      57: [{
        registration_id: 1001,
        qr_token: '22222222-2222-4222-8222-222222222222',
        first_name: 'Maria',
        last_name: 'Santos',
        attendee_status: 'not_checked_in',
        payment_status: 'unpaid',
        checked_in_at: null,
      }],
    };
    await service.set('plv.checkin.cache.v1', cache);
    const loaded = await service.get<typeof cache>('plv.checkin.cache.v1');
    expect(loaded?.[57]).toHaveLength(1);
    expect(loaded?.[57][0].qr_token).toBe('22222222-2222-4222-8222-222222222222');
    expect(await service.get('plv.checkin.nonexistent')).toBeNull();
  });

  it('TC-NOSQL-03a: appends to the offline queue from a new service instance and preserves order', async () => {
    await service.set('plv.checkin.queue.v1', [{ client_id: 'a', registration_id: 1 }]);
    const secondInstance = new StorageService();
    const existing = (await secondInstance.get<any[]>('plv.checkin.queue.v1')) ?? [];
    await secondInstance.set('plv.checkin.queue.v1', [...existing, { client_id: 'b', registration_id: 2 }]);
    const finalQueue = await service.get<any[]>('plv.checkin.queue.v1');
    expect(finalQueue?.map((x) => x.client_id)).toEqual(['a', 'b']);
  });

  it('TC-NOSQL-03b: removes queue key after successful sync', async () => {
    await service.set('plv.checkin.queue.v1', [{ client_id: 'a' }]);
    await service.remove('plv.checkin.queue.v1');
    expect(await service.get('plv.checkin.queue.v1')).toBeNull();
  });

  it('TC-NOSQL-03c: clears all stored keys', async () => {
    await service.set('plv.checkin.queue.v1', [1]);
    await service.set('plv.checkin.lastSync.v1', '2026-12-06T10:05:00Z');
    await service.clear();
    expect(await service.get('plv.checkin.queue.v1')).toBeNull();
    expect(await service.get('plv.checkin.lastSync.v1')).toBeNull();
  });

  it('TC-NOSQL-03d: rejects unsupported value (function) and preserves previous stored value', async () => {
    await service.set('plv.checkin.lastSync.v1', '2026-12-06T10:05:00Z');
    await expect(service.set('plv.checkin.lastSync.v1', (() => {}) as any)).rejects.toThrow();
    expect(await service.get('plv.checkin.lastSync.v1')).toBe('2026-12-06T10:05:00Z');
  });
});
