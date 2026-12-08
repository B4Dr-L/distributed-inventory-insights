package com.example.insights.model;

import jakarta.persistence.*;

@Entity
@Table(name = "customers")
public class Customer {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "full_name", nullable = false)
    private String fullName;

    @Column(nullable = false, unique = true)
    private String email;

    @Column(nullable = false, length = 32)
    private String segment; // VIP, REGULAR, AT_RISK

    @Column(nullable = false, length = 100)
    private String city;

    public Customer() {
    }

    public Customer(String fullName, String email, String segment, String city) {
        this.fullName = fullName;
        this.email = email;
        this.segment = segment;
        this.city = city;
    }

    public Long getId() {
        return id;
    }

    public String getFullName() {
        return fullName;
    }

    public String getEmail() {
        return email;
    }

    public String getSegment() {
        return segment;
    }

    public String getCity() {
        return city;
    }
}
