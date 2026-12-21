import type { ItemsApi } from './items';
import type { Item, NewItem } from './types';

const STORAGE_KEY = 'shopping-list-items';

/** Key per signed-in user, so two accounts in the same browser don't share a list. */
function storageKey(userId: string | null): string {
	return userId ? `${STORAGE_KEY}:${userId}` : STORAGE_KEY;
}

function read(key: string): Item[] {
	try {
		const items = JSON.parse(localStorage.getItem(key) ?? '[]');
		return Array.isArray(items) ? items : [];
	} catch {
		return [];
	}
}

function write(key: string, items: Item[]): void {
	localStorage.setItem(key, JSON.stringify(items));
}

function toItem(item: NewItem): Item {
	return { id: crypto.randomUUID(), name: item.name.trim(), source: item.source ?? 'manual' };
}

/** Shopping list stored in the browser's local storage instead of the backend. */
export function createLocalItemsApi(getUserId: () => string | null): ItemsApi {
	return {
		async list() {
			return read(storageKey(getUserId()));
		},
		async create(newItem) {
			const key = storageKey(getUserId());
			const item = toItem(newItem);
			write(key, [...read(key), item]);
			return item;
		},
		async createMany(newItems) {
			const key = storageKey(getUserId());
			const created = newItems.map(toItem);
			write(key, [...read(key), ...created]);
			return created;
		},
		async remove(id) {
			const key = storageKey(getUserId());
			write(
				key,
				read(key).filter((item) => item.id !== id)
			);
		}
	};
}
