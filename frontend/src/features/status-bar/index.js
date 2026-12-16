// features/status-bar — ทางเข้าเดียว (public API) ของ feature นี้: feature อื่น/app import ผ่านไฟล์นี้เท่านั้น
// ไฟล์ใน feature: headerStatus.js, statusPopover.js
import './statusPopover.js';

export { refreshHeaderSignals, updateClock } from './headerStatus.js';
export { setConnectionStatus } from './statusPopover.js';
