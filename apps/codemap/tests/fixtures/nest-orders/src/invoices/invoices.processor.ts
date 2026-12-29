import { Processor, WorkerHost } from '@nestjs/bullmq';

@Processor('invoices')
export class InvoicesProcessor extends WorkerHost {
  async process(job: { data: unknown }) {
    return job.data;
  }
}
