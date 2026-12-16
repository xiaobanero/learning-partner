import { csrfHeaders } from './client'

export interface IndexConfig {
  embedding_model:string
  provider_version:string
  dimension:number
  chunk_size:number
  overlap:number
}

export interface Library {
  id:string
  name:string
  description:string
  created_at:string
  updated_at:string
  doc_count:number
  chunk_count:number
  entity_count:number
  index_status:'empty'|'rebuild_required'
  active:IndexConfig
  pending:IndexConfig|null
}

export class LibraryError extends Error {
  constructor(message:string, readonly status:number, readonly names:string[]=[], readonly count=0) {
    super(message)
  }
}

export async function requestLibraries<T = Library[]>(id='', method='GET', data?:unknown):Promise<T> {
  try {
    const response = await fetch('/api/v1/kb'+(id ? '/'+encodeURIComponent(id) : ''), {
      method, cache:'no-store',
      headers:{'Content-Type':'application/json', ...csrfHeaders()},
      body: data === undefined ? undefined : JSON.stringify(data)
    })
    const body = await response.json()
    if (!response.ok || body.code !== 0) {
      throw new LibraryError(body.message,response.status,body.data?.rebuild_required,body.data?.doc_count)
    }
    return body.data
  } catch (error) {
    if (error instanceof LibraryError) throw error
    throw new LibraryError('无法连接本机服务，请稍后重试',0)
  }
}
