// These bounds are the first of two gates: they reject an oversized body with a 400 before
// it costs a gRPC call. The runtime enforces its own configured limits again (413), because
// it is the component that pays for embeddings and storage.
import { IsOptional, IsString, Length } from 'class-validator';

export const MAX_DOCUMENT_CHARS = 50_000;

export class IngestDocumentDto {
  @IsString()
  @Length(1, 200)
  title!: string;

  /** Stable id of the document (path or URL). Re-ingesting the same source replaces it. */
  @IsOptional()
  @IsString()
  @Length(1, 300)
  source?: string;

  /** Plain text or Markdown. */
  @IsString()
  @Length(1, MAX_DOCUMENT_CHARS)
  text!: string;
}
