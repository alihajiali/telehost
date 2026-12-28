// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { PreviewViewer } from './components';
import { setCsrf } from './api';
import type { PreviewData } from './types';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

const document:PreviewData={file:{id:'file-id',filename:'notes.docx',size:123},preview_kind:'office',content_url:'/file',text:'',truncated:false,office_kind:'word',sections:[{path:'word/document.xml',title:'سند',items:[{id:'0',text:'Before'}]}]};

it('shows a shared Office document without edit controls',()=>{
 render(<PreviewViewer data={document}/>);
 expect(screen.getByText('Before')).toBeTruthy();
 expect(screen.queryByRole('button',{name:'ذخیره نسخه جدید'})).toBeNull();
});

it('saves an edited Office copy through the owner API',async()=>{
 const fetchMock=vi.fn().mockResolvedValue(new Response(JSON.stringify({id:'new-file',filename:'notes (edited).docx'}),{status:201,headers:{'Content-Type':'application/json'}}));
 vi.stubGlobal('fetch',fetchMock);setCsrf('csrf-fixture');
 const onSaved=vi.fn(),user=userEvent.setup();
 render(<PreviewViewer data={document} onSaved={onSaved}/>);
 expect(screen.getByText('ویرایشگر کامل Office هنوز روی سرور فعال نیست.')).toBeTruthy();
 await user.clear(screen.getByRole('textbox'));
 await user.type(screen.getByRole('textbox'),'After');
 await user.click(screen.getByRole('button',{name:'ذخیره نسخه جدید'}));
 await waitFor(()=>expect(onSaved).toHaveBeenCalled());
 expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/objects/file-id/office-copy');
 expect(JSON.parse(fetchMock.mock.calls[0][1].body).changes).toEqual([{path:'word/document.xml',id:'0',text:'After'}]);
});

it('opens the full Office suite when the server enables it',async()=>{
 const destroyEditor=vi.fn(),DocEditor=vi.fn().mockImplementation(function(){return {destroyEditor};});
 vi.stubGlobal('DocsAPI',{DocEditor});
 const fetchMock=vi.fn().mockResolvedValue(new Response(JSON.stringify({api_url:'https://office.example.test/api.js',config:{documentType:'word'}}),{status:200,headers:{'Content-Type':'application/json'}}));
 vi.stubGlobal('fetch',fetchMock);
 const view=render(<PreviewViewer data={{...document,office_editor_available:true}} onSaved={vi.fn()}/>);
 await waitFor(()=>expect(DocEditor).toHaveBeenCalledWith('onlyoffice-editor',{documentType:'word'}));
 expect(screen.queryByRole('textbox')).toBeNull();
 expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/objects/file-id/office-editor');
 view.unmount();expect(destroyEditor).toHaveBeenCalledOnce();
});
