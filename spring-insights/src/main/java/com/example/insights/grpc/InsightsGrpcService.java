package com.example.insights.grpc;

import com.example.insights.model.Customer;
import com.example.insights.model.CustomerOrder;
import com.example.insights.model.OrderItem;
import com.example.insights.repository.CustomerOrderRepository;
import com.example.insights.repository.CustomerRepository;
import com.example.insights.repository.OrderItemRepository;
import io.grpc.Status;
import io.grpc.stub.StreamObserver;
import net.devh.boot.grpc.server.service.GrpcService;
import org.springframework.data.domain.PageRequest;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Instant;
import java.util.List;
import java.util.Locale;

@GrpcService
public class InsightsGrpcService extends InsightsServiceGrpc.InsightsServiceImplBase {

    private final CustomerRepository customerRepository;
    private final CustomerOrderRepository orderRepository;
    private final OrderItemRepository orderItemRepository;
    private final TransactionTemplate txTemplate;

    public InsightsGrpcService(
            CustomerRepository customerRepository,
            CustomerOrderRepository orderRepository,
            OrderItemRepository orderItemRepository,
            TransactionTemplate txTemplate
    ) {
        this.customerRepository = customerRepository;
        this.orderRepository = orderRepository;
        this.orderItemRepository = orderItemRepository;
        this.txTemplate = txTemplate;
    }

    @Override
    @Transactional(readOnly = true)
    public void getCustomer(CustomerRequest request, StreamObserver<CustomerResponse> responseObserver) {
        long customerId = request.getCustomerId();
        if (customerId <= 0) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("customer_id must be a positive integer")
                    .asRuntimeException());
            return;
        }

        customerRepository.findById(customerId).ifPresentOrElse(
                customer -> {
                    responseObserver.onNext(toCustomerResponse(customer));
                    responseObserver.onCompleted();
                },
                () -> responseObserver.onError(Status.NOT_FOUND
                        .withDescription("Customer not found for ID: " + customerId)
                        .asRuntimeException())
        );
    }

    @Override
    @Transactional(readOnly = true)
    public void listCustomers(ListCustomersRequest request, StreamObserver<CustomerListResponse> responseObserver) {
        String segment = request.getSegment().trim();
        List<Customer> customers = segment.isEmpty()
                ? customerRepository.findAllByOrderByIdAsc()
                : customerRepository.findBySegmentIgnoreCaseOrderByIdAsc(segment);

        CustomerListResponse.Builder builder = CustomerListResponse.newBuilder();
        for (Customer c : customers) {
            builder.addCustomers(toCustomerResponse(c));
        }

        responseObserver.onNext(builder.build());
        responseObserver.onCompleted();
    }

    @Override
    public void createOrder(CreateOrderRequest request, StreamObserver<OrderResponse> responseObserver) {
        long customerId = request.getCustomerId();
        if (customerId <= 0) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("customer_id must be a positive integer")
                    .asRuntimeException());
            return;
        }
        if (request.getItemsList().isEmpty()) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("Order must contain at least one item")
                    .asRuntimeException());
            return;
        }

        double totalCalc = 0.0;
        for (OrderItemInput input : request.getItemsList()) {
            if (input.getItemSku().trim().isEmpty() || input.getQuantity() <= 0 || input.getUnitPrice() < 0) {
                responseObserver.onError(Status.INVALID_ARGUMENT
                        .withDescription("Each order item requires a non-empty SKU, positive quantity, and non-negative unit_price")
                        .asRuntimeException());
                return;
            }
            totalCalc += input.getQuantity() * input.getUnitPrice();
        }
        final double total = Math.round(totalCalc * 100.0) / 100.0;

        // commit transaction before replying so immediate follow-up queries see the order
        try {
            OrderResponse response = txTemplate.execute(status -> {
                Customer customer = customerRepository.findById(customerId).orElse(null);
                if (customer == null) {
                    throw Status.NOT_FOUND
                            .withDescription("Customer not found for ID: " + customerId)
                            .asRuntimeException();
                }

                CustomerOrder order = new CustomerOrder(customer, "CONFIRMED", total, Instant.now());
                for (OrderItemInput input : request.getItemsList()) {
                    order.addItem(new OrderItem(
                            input.getItemSku().trim().toUpperCase(Locale.ROOT),
                            input.getQuantity(),
                            input.getUnitPrice()
                    ));
                }

                CustomerOrder saved = orderRepository.save(order);
                return toOrderResponse(saved);
            });
            responseObserver.onNext(response);
            responseObserver.onCompleted();
        } catch (io.grpc.StatusRuntimeException ex) {
            responseObserver.onError(ex);
        }
    }

    @Override
    @Transactional(readOnly = true)
    public void getCustomerOrders(CustomerRequest request, StreamObserver<OrderListResponse> responseObserver) {
        long customerId = request.getCustomerId();
        if (customerId <= 0) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("customer_id must be a positive integer")
                    .asRuntimeException());
            return;
        }
        if (!customerRepository.existsById(customerId)) {
            responseObserver.onError(Status.NOT_FOUND
                    .withDescription("Customer not found for ID: " + customerId)
                    .asRuntimeException());
            return;
        }

        List<CustomerOrder> orders = orderRepository.findByCustomerIdOrderByCreatedAtDesc(customerId);
        OrderListResponse.Builder builder = OrderListResponse.newBuilder();
        for (CustomerOrder order : orders) {
            builder.addOrders(toOrderResponse(order));
        }

        responseObserver.onNext(builder.build());
        responseObserver.onCompleted();
    }

    @Override
    @Transactional(readOnly = true)
    public void getTopSellingSkus(TopSkusRequest request, StreamObserver<TopSkusResponse> responseObserver) {
        int limit = request.getLimit() > 0 ? Math.min(request.getLimit(), 50) : 5;
        List<Object[]> rows = orderItemRepository.findTopSellingSkus(PageRequest.of(0, limit));

        TopSkusResponse.Builder builder = TopSkusResponse.newBuilder();
        for (Object[] row : rows) {
            String sku = (String) row[0];
            int units = ((Number) row[1]).intValue();
            double revenue = Math.round(((Number) row[2]).doubleValue() * 100.0) / 100.0;
            builder.addSkus(SkuSalesSummary.newBuilder()
                    .setItemSku(sku)
                    .setTotalUnitsSold(units)
                    .setTotalRevenue(revenue)
                    .build());
        }

        responseObserver.onNext(builder.build());
        responseObserver.onCompleted();
    }

    private CustomerResponse toCustomerResponse(Customer c) {
        return CustomerResponse.newBuilder()
                .setId(c.getId())
                .setFullName(c.getFullName())
                .setEmail(c.getEmail())
                .setSegment(c.getSegment())
                .setCity(c.getCity())
                .build();
    }

    private OrderResponse toOrderResponse(CustomerOrder order) {
        OrderResponse.Builder builder = OrderResponse.newBuilder()
                .setId(order.getId())
                .setCustomerId(order.getCustomer().getId())
                .setStatus(order.getStatus())
                .setTotalAmount(order.getTotalAmount())
                .setCreatedAt(order.getCreatedAt().toString());

        for (OrderItem item : order.getItems()) {
            builder.addItems(OrderItemDetail.newBuilder()
                    .setItemSku(item.getItemSku())
                    .setQuantity(item.getQuantity())
                    .setUnitPrice(item.getUnitPrice())
                    .build());
        }
        return builder.build();
    }
}
