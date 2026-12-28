import { describe, expect, it } from 'vitest';
import { folderUrl, kind, selectionRange, size } from './utils';

describe('Drive interactions',()=>{
 it('supports replace, toggle, and contiguous Shift selection',()=>{
  const ids=['a','b','c','d'];
  expect([...selectionRange(ids,new Set(['a']),'b','a',false,false)]).toEqual(['b']);
  expect([...selectionRange(ids,new Set(['a']),'c','a',false,true)]).toEqual(['a','c']);
  expect([...selectionRange(ids,new Set(['a','c']),'c','a',false,true)]).toEqual(['a']);
  expect([...selectionRange(ids,new Set(['a']),'d','b',true,false)]).toEqual(['b','c','d']);
 });
 it('keeps Unicode and reserved path characters in the folder query',()=>{
  expect(folderUrl('bucket','مالی & 2026/')).toBe('/drive/folders/bucket?prefix=%D9%85%D8%A7%D9%84%DB%8C+%26+2026%2F');
 });
 it('treats HTML and SVG as text, not executable image previews',()=>{
  expect(kind('test.svg')).toBe('text');expect(kind('index.html')).toBe('text');expect(kind('photo.PNG')).toBe('image');expect(kind('archive.zip')).toBe('file');
 });
 it('formats real storage usage without inventing a quota',()=>{expect(size(0)).toBe('0 B');expect(size(1024)).toBe('1 KB');expect(size(2*1024*1024)).toBe('2 MB');});
});
