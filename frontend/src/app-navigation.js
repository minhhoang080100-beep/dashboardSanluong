export const operations = [
  ['#production', 'Sản lượng thông qua'],
  ['#cargo', 'Mặt hàng'],
  ['#voyages', 'Chuyến tàu'],
  ['#customers', 'Khách hàng'],
  ['#data-quality', 'Kiểm tra dữ liệu'],
];

export function primaryRoute(hash) {
  if (operations.some(([href]) => href === hash)) return '#production';
  return hash === '#api-inspector' ? '#admin' : hash;
}

function fullScope(user) {
  return Array.isArray(user?.terminals)
    && ['cua_lo', 'ben_thuy'].every((terminal) => user.terminals.includes(terminal));
}

export function canInspectApis(user) {
  return user?.role === 'admin' && fullScope(user);
}

export function canManageBusiness(user) {
  return user?.role === 'admin' && fullScope(user);
}

export function permittedHash(hash, user) {
  if (hash === '#business') {
    const reader = user?.business_reader === true && ['viewer', 'manager'].includes(user.role) && fullScope(user);
    return canManageBusiness(user) || reader ? hash : '#overview';
  }
  if (hash === '#admin') return user?.role === 'admin' ? hash : '#overview';
  if (hash === '#api-inspector') return canInspectApis(user) ? hash : '#overview';
  return ['#overview', '#production', '#cargo', '#voyages', '#customers', '#data-quality', '#management'].includes(hash) ? hash : '#overview';
}
