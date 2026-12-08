package com.example.insights.seed;

import com.example.insights.model.Customer;
import com.example.insights.model.CustomerOrder;
import com.example.insights.model.OrderItem;
import com.example.insights.repository.CustomerOrderRepository;
import com.example.insights.repository.CustomerRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;

@Component
public class InsightsDataSeeder implements CommandLineRunner {

    private static final Logger log = LoggerFactory.getLogger(InsightsDataSeeder.class);

    private final CustomerRepository customerRepository;
    private final CustomerOrderRepository orderRepository;

    public InsightsDataSeeder(CustomerRepository customerRepository, CustomerOrderRepository orderRepository) {
        this.customerRepository = customerRepository;
        this.orderRepository = orderRepository;
    }

    @Override
    @Transactional
    public void run(String... args) {
        if (customerRepository.count() > 0) {
            log.info("Insights DB already seeded ({} customers). Skipping.", customerRepository.count());
            return;
        }

        Customer elena = customerRepository.save(new Customer("Elena Vance", "elena.vance@vancedesign.io", "VIP", "Seattle"));
        Customer marcus = customerRepository.save(new Customer("Marcus Chen", "m.chen@apexstudios.co", "VIP", "San Francisco"));
        Customer sofia = customerRepository.save(new Customer("Sofia Al-Mansoor", "sofia@cloudscale.dev", "VIP", "Austin"));
        Customer liam = customerRepository.save(new Customer("Liam O'Connor", "liam.oconnor@mail.com", "REGULAR", "Chicago"));
        Customer priya = customerRepository.save(new Customer("Priya Patel", "priya.patel@techworks.io", "REGULAR", "Boston"));
        Customer lucas = customerRepository.save(new Customer("Lucas Moreau", "l.moreau@studio-m.fr", "REGULAR", "New York"));
        Customer noah = customerRepository.save(new Customer("Noah Brooks", "noah.brooks@freelance.net", "AT_RISK", "Denver"));
        Customer hannah = customerRepository.save(new Customer("Hannah Kim", "hannah.kim@creativeco.io", "AT_RISK", "Los Angeles"));

        Instant now = Instant.now();

        List<CustomerOrder> orders = List.of(
                buildOrder(elena, "COMPLETED", now.minus(12, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-MON-4K27", 6, 449.99),
                        new OrderItem("NV-HUB-USBC9", 10, 89.99)
                )),
                buildOrder(elena, "COMPLETED", now.minus(3, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-LAP-PRO15", 3, 1499.00),
                        new OrderItem("NV-HUB-USBC9", 8, 89.99)
                )),
                buildOrder(marcus, "COMPLETED", now.minus(10, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-HUB-USBC9", 12, 89.99),
                        new OrderItem("NV-SSD-2TB", 10, 159.99)
                )),
                buildOrder(marcus, "PROCESSING", now.minus(1, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-MON-4K27", 5, 449.99),
                        new OrderItem("NV-KBD-MECH", 4, 129.99)
                )),
                buildOrder(sofia, "COMPLETED", now.minus(9, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-LAP-PRO15", 4, 1499.00),
                        new OrderItem("NV-MON-UW34", 4, 699.99),
                        new OrderItem("NV-KBD-MECH", 5, 129.99)
                )),
                buildOrder(liam, "COMPLETED", now.minus(7, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-MOU-PRO", 6, 79.99),
                        new OrderItem("NV-CHG-140W", 5, 69.99)
                )),
                buildOrder(priya, "COMPLETED", now.minus(6, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-SSD-2TB", 8, 159.99),
                        new OrderItem("NV-CAM-4K", 4, 119.99)
                )),
                buildOrder(lucas, "COMPLETED", now.minus(4, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-LAP-AIR13", 2, 1099.00),
                        new OrderItem("NV-MOU-PRO", 4, 79.99),
                        new OrderItem("NV-STD-ALU", 4, 49.99)
                )),
                buildOrder(noah, "DELAYED", now.minus(5, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-HUB-USBC9", 7, 89.99),
                        new OrderItem("NV-KBD-MECH", 3, 129.99)
                )),
                buildOrder(hannah, "BACKORDERED", now.minus(2, ChronoUnit.DAYS), List.of(
                        new OrderItem("NV-MON-4K27", 10, 449.99),
                        new OrderItem("NV-SSD-2TB", 7, 159.99)
                ))
        );

        orderRepository.saveAll(orders);
        log.info("Seeded NovaTech Insights DB with 8 customers and {} orders.", orders.size());
    }

    private CustomerOrder buildOrder(Customer customer, String status, Instant createdAt, List<OrderItem> items) {
        double total = 0.0;
        for (OrderItem item : items) {
            total += item.getQuantity() * item.getUnitPrice();
        }
        total = Math.round(total * 100.0) / 100.0;

        CustomerOrder order = new CustomerOrder(customer, status, total, createdAt);
        for (OrderItem item : items) {
            order.addItem(item);
        }
        return order;
    }
}
