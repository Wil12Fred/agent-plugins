import { Column, Entity, PrimaryGeneratedColumn } from 'typeorm';

@Entity('orders')
export class Order {
  @PrimaryGeneratedColumn('uuid')
  id: string;

  @Column()
  userId: string;
}

@Entity()
export class Note {
  @PrimaryGeneratedColumn()
  id: number;
}
