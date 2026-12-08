package com.example.inventory.model;

import jakarta.persistence.*;
import java.time.Instant;

@Entity
@Table(name = "stock_movements")
public class StockMovement {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, length = 64)
    private String sku;

    @Column(nullable = false)
    private int delta;

    @Column(nullable = false, length = 32)
    private String reason;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public StockMovement() {
    }

    public StockMovement(String sku, int delta, String reason, Instant createdAt) {
        this.sku = sku;
        this.delta = delta;
        this.reason = reason;
        this.createdAt = createdAt;
    }

    public Long getId() {
        return id;
    }

    public String getSku() {
        return sku;
    }

    public int getDelta() {
        return delta;
    }

    public String getReason() {
        return reason;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }
}
