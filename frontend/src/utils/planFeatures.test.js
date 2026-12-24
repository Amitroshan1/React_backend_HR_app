import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isCompanyAdmin,
  isNativeCompanyAdmin,
  postLoginHomePath,
  usesAdminHome,
} from './planFeatures.js';

const nativeAdmin = { emp_type: 'Admin', tenant_id: 2 };
const platformOwner = {
  emp_type: 'Admin',
  tenant_id: 1,
  is_platform_super_admin: true,
};
const delegatedManage = {
  emp_type: 'Employee',
  tenant_id: 2,
  company_admin_manage: true,
  module_access: { admin: true, hr: true },
};
const delegatedHrManage = {
  emp_type: 'Human Resource',
  tenant_id: 2,
  company_admin_manage: true,
  module_access: { admin: true, hr: true },
};
const delegatedView = {
  emp_type: 'Employee',
  tenant_id: 2,
  admin_view_only: true,
  module_access: { admin: true },
};

test('native Company Admin stays distinct from a delegated Admin Manage grant', () => {
  assert.equal(isNativeCompanyAdmin(nativeAdmin), true);
  assert.equal(isCompanyAdmin(nativeAdmin), true);
  assert.equal(usesAdminHome(nativeAdmin), true);

  assert.equal(isNativeCompanyAdmin(delegatedManage), false);
  assert.equal(isCompanyAdmin(delegatedManage), true);
  assert.equal(usesAdminHome(delegatedManage), false);
});

test('delegated Admin View and Manage land on the employee dashboard', () => {
  assert.equal(postLoginHomePath(delegatedManage), '/dashboard');
  assert.equal(postLoginHomePath(delegatedHrManage), '/dashboard');
  assert.equal(postLoginHomePath(delegatedView), '/dashboard');
  assert.equal(postLoginHomePath({ emp_type: 'Employee', tenant_id: 2 }), '/dashboard');
  assert.equal(postLoginHomePath({ emp_type: 'HR Admin', tenant_id: 2 }), '/dashboard');
});

test('Platform Super Admin and native Company Admin still land on Admin', () => {
  assert.equal(postLoginHomePath(nativeAdmin), '/admin');
  assert.equal(postLoginHomePath({ emp_type: 'Administrator', tenant_id: 2 }), '/admin');
  assert.equal(postLoginHomePath(platformOwner), '/admin');
  assert.equal(usesAdminHome(platformOwner), true);
});

test('a blocked Admin module keeps native Company Admin on the employee dashboard', () => {
  assert.equal(
    postLoginHomePath({ ...nativeAdmin, module_access: { admin: false } }),
    '/dashboard',
  );
});
