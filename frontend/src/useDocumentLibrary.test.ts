import {beforeEach,describe,it,expect,vi} from 'vitest'
import {nextTick,ref} from 'vue'
const mock=vi.hoisted(()=>({api:vi.fn()}))
vi.mock('./api',()=>mock)
import {useDocumentLibrary} from './useDocumentLibrary'

beforeEach(()=>{mock.api.mockReset()})

describe('workspace document operations',()=>{
 it('does not display a late source response after a workspace switch',async()=>{
  let resolve!:(value:unknown)=>void
  mock.api.mockImplementationOnce(()=>new Promise(done=>{resolve=done}))
  const workspace=ref<{id:string}|null>({id:'first'})
  const library=useDocumentLibrary(workspace,async operation=>{await operation()})
  const pending=library.inspectDocument({id:'private-document',name:'private',status:'ready',index_version:1,pending_version:0,created_at:'',updated_at:''})
  workspace.value={id:'second'};await nextTick()
  resolve([{id:'secret',text:'private source'}]);await pending
  expect(library.selectedDocument.value).toBeNull()
  expect(library.documentChunks.value).toEqual([])
  expect(mock.api.mock.calls[0][1].headers['X-Workspace-ID']).toBe('first')
 })
 it('ignores an old request error without replacing the new workspace error state',async()=>{
  let reject!:(value:unknown)=>void
  mock.api.mockImplementationOnce(()=>new Promise((_,fail)=>{reject=fail}))
  const workspace=ref<{id:string}|null>({id:'first'})
  const library=useDocumentLibrary(workspace,async operation=>{await operation()})
  library.documentQuery.value='policy'
  const pending=library.searchDocuments();workspace.value={id:'second'};await nextTick()
  reject(new Error('old workspace transport error'));await pending
  expect(library.documentSearchBusy.value).toBe(false)
  expect(library.documentResults.value).toEqual([])
 })
})

describe('workspace document list refresh',()=>{
 const doc={id:'old',name:'old.txt',status:'ready',index_version:1,pending_version:0,created_at:'',updated_at:''}

 function setup(){
   const workspace=ref({id:'a',role:'researcher'})
   const library=useDocumentLibrary(workspace,async operation=>{await operation()})
   return {workspace,library}
 }

 it('keeps the new list when an earlier workspace response arrives after navigation',async()=>{
   const {workspace,library}=setup()
   let resolve!:(rows:unknown)=>void
   mock.api.mockImplementationOnce(()=>new Promise(done=>{resolve=done}))
   const first=library.refreshDocuments()
   workspace.value={id:'b',role:'researcher'}
   const fresh=[{...doc,id:'new',name:'new.txt'}]
   mock.api.mockResolvedValueOnce(fresh)
   await library.refreshDocuments()
   resolve([doc])
   await first
   expect(library.documents.value).toEqual(fresh)
   expect(mock.api).toHaveBeenNthCalledWith(1,'/api/documents',{headers:{'X-Workspace-ID':'a'}})
   expect(mock.api).toHaveBeenNthCalledWith(2,'/api/documents',{headers:{'X-Workspace-ID':'b'}})
 })

 it('discards a poll from before a same-tick round trip to another workspace',async()=>{
   const {workspace,library}=setup()
   mock.api.mockResolvedValueOnce([doc])
   await library.refreshDocuments()
   library.documentQuery.value='previous search'
   mock.api.mockResolvedValueOnce([doc])
   const poll=library.refreshDocuments()
   workspace.value={id:'b',role:'viewer'}
   workspace.value={id:'a',role:'researcher'}
   await poll
   expect(library.documents.value).toEqual([])
   expect(library.documentQuery.value).toBe('')
 })

 it('ignores a stale list failure on a role change and surfaces current errors',async()=>{
   const {workspace,library}=setup()
   mock.api.mockRejectedValueOnce(new Error('old list'))
   const first=library.refreshDocuments()
   workspace.value.role='viewer'
   await first
   mock.api.mockRejectedValueOnce(new Error('current list'))
   await expect(library.refreshDocuments()).rejects.toThrow('current list')
 })

 it('clears replacement state and avoids refreshing an old workspace after a late write',async()=>{
   const {workspace,library}=setup()
   const event={target:{files:[new File(['content'],'replacement.txt')],value:'selected'}} as unknown as Event
   library.chooseReplacement(doc)
   mock.api.mockResolvedValueOnce({})
   const pending=library.replaceDocument(event)
   expect(library.replacingId.value).toBe(doc.id)
   workspace.value={id:'b',role:'researcher'}
   expect(library.replacingId.value).toBe('')
   await pending
   await library.replaceDocument(event)
   expect(mock.api).toHaveBeenCalledTimes(1)
   expect(mock.api).toHaveBeenCalledWith('/api/documents/old',expect.objectContaining({
     method:'PUT',headers:{'X-Workspace-ID':'a'},
   }))
 })
 it('ignores old polls and errors after a newer refresh of the same workspace',async()=>{
   const {library}=setup()
   let resolve!:(rows:unknown)=>void, reject!:(error:Error)=>void
   mock.api.mockImplementationOnce(()=>new Promise(done=>{resolve=done}))
   const stale=library.refreshDocuments()
   mock.api.mockImplementationOnce(()=>new Promise((_,fail)=>{reject=fail}))
   const failing=library.refreshDocuments()
   mock.api.mockResolvedValueOnce([])
   await library.refreshDocuments()
   resolve([doc])
   await stale
   expect(library.documents.value).toEqual([])
   reject(new Error('stale poll'))
   await failing
 })

 it('lets a slow poll finish even when the next polling tick fires',async()=>{
   const {library}=setup()
   let resolve!:(rows:unknown)=>void
   mock.api.mockImplementationOnce(()=>new Promise(done=>{resolve=done}))
   const poll=library.pollDocuments()
   library.pollDocuments()
   expect(mock.api).toHaveBeenCalledTimes(1)
   resolve([doc])
   await poll
   expect(library.documents.value).toEqual([doc])
   mock.api.mockResolvedValueOnce([])
   await library.pollDocuments()
   expect(library.documents.value).toEqual([])
 })

})
