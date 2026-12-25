import { HttpService } from '@nestjs/axios';
import { InjectQueue } from '@nestjs/bullmq';
import { Injectable } from '@nestjs/common';
import { InjectRepository } from '@nestjs/typeorm';
import { Queue } from 'bullmq';
import { Repository } from 'typeorm';
import { PrismaService } from '../prisma.service';
import { CreateOrderDto } from './dto';
import { Note, Order } from './order.entity';

@Injectable()
export class OrdersService {
  constructor(
    @InjectRepository(Order) private readonly orders: Repository<Order>,
    @InjectRepository(Note) private readonly notes: Repository<Note>,
    @InjectQueue('invoices') private readonly invoices: Queue,
    private readonly http: HttpService,
    private readonly prisma: PrismaService,
  ) {}

  async findOne(id: string): Promise<Order | null> {
    const order = await this.orders.findOne({ where: { id } });
    await this.audit(id);
    return order;
  }

  async list(status: string) {
    const notes = await this.notes.find();
    return { orders: await this.orders.findBy({ status }), notes };
  }

  async create(dto: CreateOrderDto) {
    const order = await this.orders.save(dto);
    await this.invoices.add('issue', { orderId: order.id });
    await this.http.post('https://tax.example.org/v2/quotes', { order: order.id });
    await this.http.get(this.pricingUrl(order));
    return order;
  }

  private async audit(id: string) {
    await this.prisma.auditEntry.create({ data: { orderId: id } });
  }

  private pricingUrl(order: Order): string {
    return `${process.env.PRICING_URL}/orders/${order.id}`;
  }
}
