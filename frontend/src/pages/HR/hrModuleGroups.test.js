import test from 'node:test';
import assert from 'node:assert/strict';
import {
  HR_MODULE_GROUPS, HR_DASHBOARD_PINNED_TITLES, buildGroupedModules,
  enrichModuleOption, readPinnedTitles, resolvePinnedModules, togglePin,
} from './hrModuleGroups.js';

const options = HR_MODULE_GROUPS.flatMap(group => group.titles.map(title => enrichModuleOption({ title })));

test('directory filters by display name, category and access', () => {
  const groups = buildGroupedModules(options, {});
  assert.deepEqual(groups.map(group => group.modules.length), [5, 6, 5, 3, 3]);
  const search = ' Recruitment ';
  assert.equal(buildGroupedModules(options, { search })[0].modules[0].title, 'Sign Up');
  assert.deepEqual(buildGroupedModules(options, { search, category: 'exit' }), []);
  const isAllowed = title => title !== 'Sign Up';
  assert.deepEqual(buildGroupedModules(options, { search, isAllowed }), []);
  assert.deepEqual(resolvePinnedModules(options, { titles: ['Sign Up', 'obsolete'], isAllowed }), []);
});

test('saved pins distinguish empty preferences from missing or corrupt data', t => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original);
    else delete globalThis.localStorage;
  });
  const data = new Map();
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true, value: { getItem: key => data.get(key) ?? null },
  });
  const titles = togglePin([], 'Sign Up');
  data.set('a', JSON.stringify([...titles, ...titles]));
  assert.deepEqual(readPinnedTitles('a'), titles);
  data.set('a', JSON.stringify(togglePin(titles, 'Sign Up')));
  assert.deepEqual(readPinnedTitles('a'), []);
  assert.deepEqual(readPinnedTitles('b'), HR_DASHBOARD_PINNED_TITLES);
  data.set('b', '{');
  assert.deepEqual(readPinnedTitles('b'), HR_DASHBOARD_PINNED_TITLES);
});
