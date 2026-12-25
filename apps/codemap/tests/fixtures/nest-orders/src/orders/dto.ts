export class CreateOrderDto {
  userId: string;
  couponCode?: string;
  items: string[];
}
