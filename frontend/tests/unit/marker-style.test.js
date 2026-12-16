// marker-style.test.js — สี/รูป marker กราฟ: แยก RB / ML / Fractal และกรองตาม symbol
import { describe, expect, it } from 'vitest';

import {
  MARKER_COLORS,
  filterMarkersForSymbol,
  fractalMarkerStyle,
  markerBarShiftSec,
  signalMarkerStyle,
} from '../../src/features/chart/markerStyle.js';

describe('signalMarkerStyle — Rule-Based vs ML', () => {
  it('Rule-Based CALL/PUT ใช้เขียว/แดง + ลูกศรขึ้น/ลง', () => {
    expect(signalMarkerStyle({ type: 'SETUP', direction: 'CALL' })).toEqual({
      color: MARKER_COLORS.rbCall,
      position: 'belowBar',
      shape: 'arrowUp',
    });
    expect(signalMarkerStyle({ type: 'SETUP', direction: 'PUT' })).toEqual({
      color: MARKER_COLORS.rbPut,
      position: 'aboveBar',
      shape: 'arrowDown',
    });
  });
  it('ML CALL/PUT ใช้ฟ้า/ม่วง + ลูกศรขึ้น/ลง (คนละสีกับ Rule-Based)', () => {
    expect(signalMarkerStyle({ type: 'ML', direction: 'CALL' })).toEqual({
      color: MARKER_COLORS.mlCall,
      position: 'belowBar',
      shape: 'arrowUp',
    });
    expect(signalMarkerStyle({ type: 'ML', direction: 'PUT' })).toEqual({
      color: MARKER_COLORS.mlPut,
      position: 'aboveBar',
      shape: 'arrowDown',
    });
  });
  it('สีสัญญาณทั้ง 4 แบบไม่ซ้ำกัน และไม่ซ้ำกับสี fractal', () => {
    const colors = [
      MARKER_COLORS.rbCall,
      MARKER_COLORS.rbPut,
      MARKER_COLORS.mlCall,
      MARKER_COLORS.mlPut,
      MARKER_COLORS.fractalHigh,
      MARKER_COLORS.fractalLow,
    ];
    expect(new Set(colors).size).toBe(colors.length);
  });
});

describe('fractalMarkerStyle — คนละรูปกับลูกศรสัญญาณ', () => {
  it('สูง=วงกลมทองเหนือแท่ง · ต่ำ=วงกลมเทาใต้แท่ง', () => {
    expect(fractalMarkerStyle('H')).toEqual({
      color: MARKER_COLORS.fractalHigh,
      position: 'aboveBar',
      shape: 'circle',
    });
    expect(fractalMarkerStyle('L')).toEqual({
      color: MARKER_COLORS.fractalLow,
      position: 'belowBar',
      shape: 'circle',
    });
    expect(fractalMarkerStyle('H').shape).not.toBe('arrowDown');
    expect(fractalMarkerStyle('L').shape).not.toBe('arrowUp');
  });
});

describe('markerBarShiftSec — ลูกศร SETUP อยู่แท่งที่ประเมินจริง', () => {
  it('SETUP M5 ย้อน 1 แท่ง (300 วิ), TF อื่นตาม TF ของสัญญาณ', () => {
    expect(markerBarShiftSec({ type: 'SETUP', timeframe: 'M5' })).toBe(300);
    expect(markerBarShiftSec({ type: 'SETUP', timeframe: 'M1' })).toBe(60);
    expect(markerBarShiftSec({ type: 'SETUP', timeframe: 'H1' })).toBe(3600);
    expect(markerBarShiftSec({ type: 'SETUP' })).toBe(300);
  });
  it('ML ไม่ย้อนแท่ง (ประเมินแท่งปัจจุบัน)', () => {
    expect(markerBarShiftSec({ type: 'ML', timeframe: 'M5' })).toBe(0);
    expect(markerBarShiftSec(null)).toBe(0);
  });
});

describe('filterMarkersForSymbol — กัน marker ปน symbol', () => {
  const markers = [
    { type: 'SETUP', id: 1, symbol: 'frxEURUSD' },
    { type: 'SETUP', id: 2, symbol: 'frxXAUUSD' },
    { type: 'ML', id: 3, symbol: 'frxXAUUSD' },
    { type: 'SETUP', id: 4 }, // response เก่าไม่มี symbol — คงไว้
  ];
  it('กราฟ EURUSD เห็นเฉพาะ SETUP EURUSD (+ marker เก่าที่ไม่มี symbol)', () => {
    expect(filterMarkersForSymbol(markers, 'frxEURUSD').map((m) => m.id)).toEqual([1, 4]);
  });
  it('กราฟ XAUUSD เห็นทั้ง SETUP และ ML ของ XAUUSD', () => {
    expect(filterMarkersForSymbol(markers, 'frxXAUUSD').map((m) => m.id)).toEqual([2, 3, 4]);
  });
  it('ไม่ใช่ array → [] · ไม่ระบุ symbol → คืนทั้งหมด', () => {
    expect(filterMarkersForSymbol(null, 'frxEURUSD')).toEqual([]);
    expect(filterMarkersForSymbol(markers)).toHaveLength(4);
  });
});
